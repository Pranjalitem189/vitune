from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import select

from database import SessionLocal
from models import PlaybackEvent, Track
import api.spotify as spotify

logger = logging.getLogger(__name__)

# In-memory state — tracks what was playing on the previous poll
_active_spotify_track_id: Optional[str] = None
_active_event_id: Optional[int] = None


async def poll_spotify() -> None:
    global _active_spotify_track_id, _active_event_id

    try:
        async with SessionLocal() as db:
            data = await spotify.get_currently_playing(db)

            if not data:
                # Nothing playing — close the open event if any
                if _active_event_id:
                    await _close_event(_active_event_id, db)
                    _active_spotify_track_id = None
                    _active_event_id = None
                return

            item = data["item"]
            spotify_track_id = item["id"]
            progress_ms = data.get("progress_ms", 0)

            if spotify_track_id != _active_spotify_track_id:
                # Track changed — close previous, open new
                if _active_event_id:
                    await _close_event(_active_event_id, db)

                track = await spotify.upsert_track(item, db)

                context = data.get("context") or {}
                event = PlaybackEvent(
                    track_id=track.id,
                    started_at=datetime.utcnow(),
                    progress_ms=progress_ms,
                    context_type=context.get("type"),
                    context_uri=context.get("uri"),
                )
                db.add(event)
                await db.commit()
                await db.refresh(event)

                _active_spotify_track_id = spotify_track_id
                _active_event_id = event.id

                artist_name = item["artists"][0]["name"] if item.get("artists") else "Unknown"
                logger.info(f"Now playing: {item['name']} — {artist_name}")

            else:
                # Same track — update progress and check completion
                if _active_event_id:
                    result = await db.execute(
                        select(PlaybackEvent).where(PlaybackEvent.id == _active_event_id)
                    )
                    event = result.scalar_one_or_none()
                    if event:
                        event.progress_ms = progress_ms
                        duration = item.get("duration_ms") or 1
                        if progress_ms / duration > 0.9:
                            event.completed = True
                        await db.commit()

    except Exception:
        logger.exception("Spotify poll error")


async def _close_event(event_id: int, db) -> None:
    result = await db.execute(select(PlaybackEvent).where(PlaybackEvent.id == event_id))
    event = result.scalar_one_or_none()
    if event and not event.ended_at:
        event.ended_at = datetime.utcnow()
        await db.commit()
