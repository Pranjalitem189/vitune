"""
Import Spotify Streaming History into Vitune.

Handles the standard account data export format:
  { "endTime": "YYYY-MM-DD HH:MM", "artistName": "...",
    "trackName": "...", "msPlayed": 12345 }

Usage:
    cd backend
    python import_spotify_history.py "/path/to/Spotify Account Data"

After import, run:
    python backfill_audio.py                           # analyze new tracks
    curl -X POST http://127.0.0.1:8000/api/insights/run  # re-run correlator
    curl -X POST http://127.0.0.1:8000/api/ml/train       # retrain ML model
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from database import SessionLocal
from models import Artist, DailySummary, PlaybackEvent, Track

# Plays under 30 s are labeled as skips; 30 s+ as completed.
# The <5 s bucket (auto-advance / misclick) is also captured as skip this way.
COMPLETION_THRESHOLD_MS = 30_000


def _fake_id(text: str) -> str:
    """Deterministic fake spotify_id for tracks/artists without a real one."""
    return "imported_" + hashlib.md5(text.lower().encode()).hexdigest()[:16]


def _parse_end_time(end_time: str) -> datetime:
    """Parse 'YYYY-MM-DD HH:MM' → naive UTC datetime."""
    return datetime.strptime(end_time, "%Y-%m-%d %H:%M")


def _find_files(folder: Path) -> list[Path]:
    return sorted(folder.glob("StreamingHistory_music_*.json"))


async def run_import(folder: Path) -> dict:
    files = _find_files(folder)
    if not files:
        print(f"No StreamingHistory_music_*.json files found in {folder}")
        sys.exit(1)

    print(f"Found {len(files)} file(s): {[f.name for f in files]}")

    # Load every record from every file
    raw: list[dict] = []
    for f in files:
        chunk = json.load(open(f, encoding="utf-8"))
        raw.extend(chunk)
    print(f"Total raw records: {len(raw)}")

    async with SessionLocal() as db:
        # Load Whoop dates so we only import plays with health context
        whoop_dates: set[str] = {
            str(d)
            for d in (await db.execute(select(DailySummary.date))).scalars().all()
        }
        print(f"Whoop window: {min(whoop_dates)} → {max(whoop_dates)} ({len(whoop_dates)} days)")

        # Pre-load existing tracks for fast lookup: (name_lower, artist_name_lower) → Track
        existing_tracks_by_name: dict[tuple[str, str], Track] = {}
        existing_tracks_by_sid: dict[str, Track] = {}
        for t in (await db.execute(select(Track))).scalars().all():
            existing_tracks_by_sid[t.spotify_id] = t
            # need artist name for name lookup — fetch lazily below

        existing_artists_by_name: dict[str, Artist] = {
            a.name.lower(): a
            for a in (await db.execute(select(Artist))).scalars().all()
        }
        existing_artists_by_sid: dict[str, Artist] = {
            a.spotify_id: a
            for a in (await db.execute(select(Artist))).scalars().all()
        }

        # Build (track_name_lower, artist_name_lower) → Track lookup
        for t in existing_tracks_by_sid.values():
            artist = existing_artists_by_sid.get(
                # find artist by id
                next((a.spotify_id for a in existing_artists_by_name.values() if a.id == t.artist_id), "")
            )
            if artist:
                existing_tracks_by_name[(t.name.lower(), artist.name.lower())] = t

        # Existing events for dedup: set of (track_id, ended_at)
        existing_events: set[tuple] = {
            (e.track_id, e.ended_at)
            for e in (await db.execute(select(PlaybackEvent))).scalars().all()
        }

        stats = {
            "total_raw": len(raw),
            "outside_whoop_window": 0,
            "new_artists": 0,
            "new_tracks": 0,
            "new_events": 0,
            "duplicate_events": 0,
            "completed": 0,
            "skipped": 0,
        }

        for record in raw:
            end_time_str = record.get("endTime", "")
            if not end_time_str:
                continue

            # Only import plays within the Whoop date window
            day = end_time_str[:10]
            if day not in whoop_dates:
                stats["outside_whoop_window"] += 1
                continue

            track_name  = (record.get("trackName") or "").strip()
            artist_name = (record.get("artistName") or "").strip()
            ms_played   = record.get("msPlayed") or 0

            if not track_name or not artist_name:
                continue

            ended_at   = _parse_end_time(end_time_str)
            started_at = ended_at - timedelta(milliseconds=ms_played)
            completed  = ms_played >= COMPLETION_THRESHOLD_MS

            # --- Artist ---
            artist_key = artist_name.lower()
            if artist_key not in existing_artists_by_name:
                sid = _fake_id(f"artist|{artist_key}")
                if sid not in existing_artists_by_sid:
                    artist = Artist(name=artist_name, spotify_id=sid)
                    db.add(artist)
                    await db.flush()
                    existing_artists_by_name[artist_key] = artist
                    existing_artists_by_sid[sid] = artist
                    stats["new_artists"] += 1
                else:
                    existing_artists_by_name[artist_key] = existing_artists_by_sid[sid]
            artist = existing_artists_by_name[artist_key]

            # --- Track ---
            track_key = (track_name.lower(), artist_key)
            if track_key not in existing_tracks_by_name:
                sid = _fake_id(f"track|{artist_key}|{track_name.lower()}")
                if sid not in existing_tracks_by_sid:
                    track = Track(
                        spotify_id=sid,
                        name=track_name,
                        artist_id=artist.id,
                    )
                    db.add(track)
                    await db.flush()
                    existing_tracks_by_sid[sid] = track
                    existing_tracks_by_name[track_key] = track
                    stats["new_tracks"] += 1
                else:
                    existing_tracks_by_name[track_key] = existing_tracks_by_sid[sid]
            track = existing_tracks_by_name[track_key]

            # --- PlaybackEvent dedup ---
            dedup_key = (track.id, ended_at)
            if dedup_key in existing_events:
                stats["duplicate_events"] += 1
                continue

            pe = PlaybackEvent(
                track_id=track.id,
                started_at=started_at,
                ended_at=ended_at,
                completed=completed,
                context_type="history_import",
            )
            db.add(pe)
            existing_events.add(dedup_key)
            stats["new_events"] += 1
            if completed:
                stats["completed"] += 1
            else:
                stats["skipped"] += 1

            # Flush every 500 records to keep memory low
            if stats["new_events"] % 500 == 0:
                await db.flush()
                print(f"  ... {stats['new_events']} events written")

        await db.commit()

    return stats


async def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    folder = Path(sys.argv[1]).expanduser()
    if not folder.exists():
        print(f"Path not found: {folder}")
        sys.exit(1)

    print(f"\nImporting from: {folder}\n{'─' * 56}")
    stats = await run_import(folder)

    print(f"\n{'─' * 56}")
    print(f"Import complete")
    print(f"  New tracks:          {stats['new_tracks']}")
    print(f"  New artists:         {stats['new_artists']}")
    print(f"  New events:          {stats['new_events']}")
    print(f"    completed (>=30s): {stats['completed']}")
    print(f"    skipped   (<30s):  {stats['skipped']}")
    print(f"  Duplicates skipped:  {stats['duplicate_events']}")
    print(f"  Outside Whoop window:{stats['outside_whoop_window']}")
    print(f"\nNext steps:")
    print(f"  1. Analyze audio for new tracks:")
    print(f"       python backfill_audio.py")
    print(f"  2. Re-run the correlator:")
    print(f"       curl -X POST http://127.0.0.1:8000/api/insights/run")
    print(f"  3. Retrain the ML model:")
    print(f"       curl -X POST http://127.0.0.1:8000/api/ml/train")


if __name__ == "__main__":
    asyncio.run(main())
