from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Artist, PlaybackEvent, Track, TrackHealthScore

logger = logging.getLogger(__name__)

STATES = ["focus", "energized", "recovery", "sleep", "calm"]

# How much to discount a track based on how recently it was played.
# This prevents the same songs from dominating every recommendation.
RECENCY_BUCKETS = [
    (timedelta(hours=1),  0.50),  # played < 1h ago  → heavy penalty
    (timedelta(hours=3),  0.75),  # played < 3h ago  → moderate penalty
    (timedelta(hours=6),  0.90),  # played < 6h ago  → light penalty
]
# Anything older than 6h gets no penalty (multiplier = 1.0)


def _recency_multiplier(track_id: int, recent_events: list[PlaybackEvent]) -> float:
    """
    Find the most recent play of this track and return the appropriate multiplier.
    recent_events should be pre-filtered to the last 6 hours.
    """
    now = datetime.utcnow()
    for event in recent_events:
        if event.track_id != track_id:
            continue
        age = now - event.started_at
        for threshold, multiplier in RECENCY_BUCKETS:
            if age <= threshold:
                return multiplier
        return 0.90  # within 6h but beyond 3h bucket
    return 1.0  # not played recently


def _driver_label(behavior: float, feature: float, state: str) -> str:
    """
    Explain why this track is recommended.
    The gap between behavior and feature scores tells us which dimension
    is doing the heavy lifting.
    """
    gap = behavior - feature
    if gap > 0.20:
        return f"You often play this when {state}"
    if gap < -0.20:
        return f"Audio profile suits {state}"
    if behavior > 0.65 and feature > 0.65:
        return f"Strong match — habits and audio both align"
    if behavior > 0.50:
        return f"Listening habit: {state} day"
    return f"Audio fits {state}"


def _confidence_label(combined: float) -> str:
    """Human-readable confidence tier."""
    if combined >= 0.75:
        return "high"
    if combined >= 0.50:
        return "medium"
    return "low"


async def get_recommendations(
    db: AsyncSession,
    state: str,
    limit: int = 10,
    exclude_track_id: Optional[int] = None,
) -> list[dict]:
    """
    Core recommendation function.

    Steps:
    1. Load all track-state scores for the requested state
    2. Load recent playback events (last 6h) to compute recency penalties
    3. For each candidate, compute final_score = combined_score × recency_multiplier
    4. Sort by final_score descending, exclude currently playing track
    5. Enrich with track metadata and return
    """
    if state not in STATES:
        return []

    # 1. All scored tracks for this state
    score_rows = (
        await db.execute(
            select(TrackHealthScore)
            .where(TrackHealthScore.state == state)
            .order_by(TrackHealthScore.combined_score.desc())
        )
    ).scalars().all()

    if not score_rows:
        return []

    # 2. Recent playback events — last 6 hours for recency penalty
    cutoff = datetime.utcnow() - timedelta(hours=6)
    recent_events = (
        await db.execute(
            select(PlaybackEvent)
            .where(PlaybackEvent.started_at >= cutoff)
            .order_by(PlaybackEvent.started_at.desc())
        )
    ).scalars().all()

    # 3. Score each candidate
    candidates = []
    for row in score_rows:
        if row.track_id == exclude_track_id:
            continue

        multiplier   = _recency_multiplier(row.track_id, recent_events)
        final_score  = round((row.combined_score or 0.0) * multiplier, 4)
        behavior     = row.behavior_score or 0.0
        feature      = row.feature_score  or 0.0

        candidates.append({
            "_track_id":    row.track_id,
            "_final_score": final_score,
            "_combined":    row.combined_score,
            "_behavior":    behavior,
            "_feature":     feature,
            "_recency_mul": multiplier,
        })

    # 4. Sort by final score
    candidates.sort(key=lambda x: x["_final_score"], reverse=True)
    candidates = candidates[:limit]

    # 5. Enrich with track + artist metadata
    results = []
    for c in candidates:
        track  = await db.get(Track, c["_track_id"])
        artist = await db.get(Artist, track.artist_id) if track and track.artist_id else None

        results.append({
            "track_name":    track.name if track else "Unknown",
            "artist_name":   artist.name if artist else None,
            "state":         state,
            "final_score":   c["_final_score"],
            "combined_score": c["_combined"],
            "behavior_score": round(c["_behavior"], 3),
            "feature_score":  round(c["_feature"],  3),
            "recency_penalty": c["_recency_mul"] < 1.0,
            "driver":        _driver_label(c["_behavior"], c["_feature"], state),
            "confidence":    _confidence_label(c["_combined"] or 0.0),
            "audio_features": {
                "tempo":       track.tempo,
                "energy":      track.energy,
                "valence":     track.valence,
                "danceability": track.danceability,
            } if track else None,
            "play_count": row.play_count if (row := next(
                (r for r in score_rows if r.track_id == c["_track_id"]), None
            )) else 0,
        })

    return results
