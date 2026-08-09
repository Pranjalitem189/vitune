"""
Backfill audio features for all tracks missing them.
Run from the backend directory with the venv active:
    python3 backfill_audio.py

iTunes rate limit is ~20 calls/min so we pause 3s between tracks.
Estimated time: ~3s per track.
"""
import asyncio
import logging
import time

from sqlalchemy import select

from database import init_db, SessionLocal
from models import Artist, Track
from services.audio_analysis import analyze_track

logging.basicConfig(level=logging.INFO, format="%(asctime)s — %(message)s")
logger = logging.getLogger(__name__)


async def backfill():
    await init_db()

    async with SessionLocal() as db:
        result = await db.execute(select(Track).where(Track.tempo == None))
        tracks = result.scalars().all()

    if not tracks:
        logger.info("All tracks already have audio features. Nothing to do.")
        return

    logger.info(f"Found {len(tracks)} tracks missing features. Starting (~{len(tracks) * 3}s estimated)...")

    success = 0
    failed  = 0

    for i, track in enumerate(tracks, 1):
        async with SessionLocal() as db:
            t      = await db.get(Track, track.id)
            artist = await db.get(Artist, t.artist_id) if t and t.artist_id else None
            artist_name = artist.name if artist else ""

            logger.info(f"[{i}/{len(tracks)}] {t.name} — {artist_name}")

            features = await analyze_track(
                track_name  = t.name,
                artist_name = artist_name,
                preview_url = t.preview_url,
            )

            if features:
                t.tempo            = features.get("tempo")
                t.energy           = features.get("energy")
                t.valence          = features.get("valence")
                t.danceability     = features.get("danceability")
                t.acousticness     = features.get("acousticness")
                t.instrumentalness = features.get("instrumentalness")
                t.loudness         = features.get("loudness")
                t.speechiness      = features.get("speechiness")
                t.mode             = features.get("mode")
                t.key              = features.get("key")
                t.time_signature   = features.get("time_signature")
                await db.commit()
                logger.info(f"  BPM={features.get('tempo')}  energy={features.get('energy')}  valence={features.get('valence')}")
                success += 1
            else:
                logger.warning(f"  Analysis failed — skipping")
                failed += 1

        # Respect iTunes rate limit (~20 req/min)
        if i < len(tracks):
            time.sleep(3)

    logger.info(f"\nDone. {success} succeeded, {failed} failed.")
    if success > 0:
        logger.info("Now run: curl -X POST http://127.0.0.1:8000/api/insights/run")


asyncio.run(backfill())
