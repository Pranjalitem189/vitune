from __future__ import annotations

import logging
import math
from collections import defaultdict
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Artist, DailySummary, PlaybackEvent, Track, TrackHealthScore

logger = logging.getLogger(__name__)

STATES = ["focus", "energized", "recovery", "sleep", "calm"]

# Ideal audio feature values per state.
# Each entry: (ideal_value, std_dev) — score = gaussian(feature, ideal, std)
FEATURE_PROFILES: dict[str, dict[str, tuple[float, float]]] = {
    "energized": {
        "tempo":           (140.0, 25.0),
        "energy":          (0.85,  0.15),
        "valence":         (0.75,  0.20),
        "danceability":    (0.80,  0.15),
        "acousticness":    (0.15,  0.15),
        "speechiness":     (0.10,  0.10),
        "instrumentalness":(0.30,  0.30),
    },
    "focus": {
        "tempo":           (105.0, 20.0),
        "energy":          (0.50,  0.20),
        "valence":         (0.50,  0.25),
        "danceability":    (0.45,  0.20),
        "acousticness":    (0.55,  0.25),
        "speechiness":     (0.05,  0.07),
        "instrumentalness":(0.70,  0.25),
    },
    "calm": {
        "tempo":           (85.0,  20.0),
        "energy":          (0.35,  0.20),
        "valence":         (0.50,  0.25),
        "danceability":    (0.35,  0.20),
        "acousticness":    (0.70,  0.20),
        "speechiness":     (0.05,  0.07),
        "instrumentalness":(0.50,  0.30),
    },
    "recovery": {
        "tempo":           (75.0,  20.0),
        "energy":          (0.25,  0.20),
        "valence":         (0.40,  0.25),
        "danceability":    (0.25,  0.20),
        "acousticness":    (0.75,  0.20),
        "speechiness":     (0.05,  0.07),
        "instrumentalness":(0.60,  0.25),
    },
    "sleep": {
        "tempo":           (65.0,  18.0),
        "energy":          (0.15,  0.15),
        "valence":         (0.30,  0.20),
        "danceability":    (0.15,  0.15),
        "acousticness":    (0.85,  0.15),
        "speechiness":     (0.03,  0.05),
        "instrumentalness":(0.75,  0.20),
    },
}


def _gaussian(value: float, mean: float, std: float) -> float:
    """Gaussian similarity: 1.0 when value == mean, decays with distance."""
    return math.exp(-0.5 * ((value - mean) / std) ** 2)


def classify_health_state(summary: DailySummary) -> dict[str, float]:
    """
    Given a day's Whoop data, return a 0–1 affinity score for each state.
    Scores are independent (not required to sum to 1) so a day can be
    both Calm and Focus if the data supports it.
    """
    recovery = summary.recovery_score or 50.0
    strain   = summary.strain_score   or 10.0
    sleep    = summary.sleep_score    or 50.0
    hrv      = summary.hrv_avg        or 50.0

    r = recovery / 100.0
    sl = sleep   / 100.0
    st = min(strain / 21.0, 1.0)

    affinities = {
        "energized": r * 0.55 + sl * 0.30 + st * 0.15,
        "focus":     r * 0.45 + sl * 0.35 + min(hrv / 100.0, 1.0) * 0.20,
        "calm":      (1.0 - abs(r - 0.50) * 2) * 0.60 + sl * 0.40,
        "recovery":  (1.0 - r) * 0.60 + (1.0 - sl) * 0.40,
        "sleep":     (1.0 - sl) * 0.60 + (1.0 - r) * 0.40,
    }

    # Clamp to [0, 1]
    return {k: max(0.0, min(1.0, v)) for k, v in affinities.items()}


def score_track_features(track: Track) -> dict[str, float]:
    """
    Score a track's audio features against each state's ideal profile.
    Returns a 0–1 acoustic match score per state.
    Tracks with missing features return 0.5 (neutral) for all states.
    """
    features = {
        "tempo":            track.tempo,
        "energy":           track.energy,
        "valence":          track.valence,
        "danceability":     track.danceability,
        "acousticness":     track.acousticness,
        "speechiness":      track.speechiness,
        "instrumentalness": track.instrumentalness,
    }

    # If core features are missing, return neutral
    if track.tempo is None or track.energy is None:
        return {state: 0.5 for state in STATES}

    scores = {}
    for state, profile in FEATURE_PROFILES.items():
        state_scores = []
        for feat, (ideal, std) in profile.items():
            val = features.get(feat)
            if val is None:
                continue
            # Tempo is in BPM; others are 0–1
            state_scores.append(_gaussian(val, ideal, std))
        scores[state] = round(sum(state_scores) / len(state_scores), 4) if state_scores else 0.5

    return scores


async def compute_track_state_scores(db: AsyncSession) -> int:
    """
    Main correlator function. Joins playback events with health data,
    computes behavior + feature scores, writes to track_health_scores table.
    Returns number of (track, state) rows updated.
    """
    # Load all daily summaries keyed by date
    summaries_result = await db.execute(select(DailySummary))
    summaries: dict = {s.date: s for s in summaries_result.scalars().all()}

    if not summaries:
        logger.info("Correlator: no health data available yet")
        return 0

    # Load all completed or in-progress playback events
    events_result = await db.execute(select(PlaybackEvent))
    events = events_result.scalars().all()

    if not events:
        logger.info("Correlator: no playback events available yet")
        return 0

    # Accumulate state affinity totals per track
    # track_id → state → [affinity_scores]
    track_state_affinities: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    for event in events:
        event_date = event.started_at.date()
        summary = summaries.get(event_date)
        if not summary:
            continue

        affinities = classify_health_state(summary)
        weight = 1.5 if event.completed else 1.0  # completed listens weighted higher

        for state, affinity in affinities.items():
            track_state_affinities[event.track_id][state].append(affinity * weight)

    if not track_state_affinities:
        logger.info("Correlator: no events overlap with health data")
        return 0

    # Normalise behavior scores: average affinity across all plays, then
    # scale so the top track per state gets score 1.0
    track_behavior: dict[int, dict[str, float]] = {}
    for track_id, state_lists in track_state_affinities.items():
        track_behavior[track_id] = {}
        for state, vals in state_lists.items():
            track_behavior[track_id][state] = sum(vals) / len(vals)

    # Per-state normalisation
    for state in STATES:
        max_val = max(
            (v[state] for v in track_behavior.values() if state in v),
            default=1.0,
        ) or 1.0
        for track_id in track_behavior:
            if state in track_behavior[track_id]:
                track_behavior[track_id][state] = round(
                    track_behavior[track_id][state] / max_val, 4
                )

    # Load all tracks with audio features
    tracks_result = await db.execute(select(Track))
    tracks: dict[int, Track] = {t.id: t for t in tracks_result.scalars().all()}

    # Write scores to DB
    updated = 0
    for track_id, behavior_by_state in track_behavior.items():
        track = tracks.get(track_id)
        if not track:
            continue

        feature_by_state = score_track_features(track)
        play_count = len(events)  # approximate; refine later

        for state in STATES:
            behavior = behavior_by_state.get(state, 0.0)
            feature  = feature_by_state.get(state, 0.5)
            combined = round(behavior * 0.55 + feature * 0.45, 4)

            # Upsert
            result = await db.execute(
                select(TrackHealthScore).where(
                    TrackHealthScore.track_id == track_id,
                    TrackHealthScore.state == state,
                )
            )
            row = result.scalar_one_or_none()
            if row:
                row.behavior_score = behavior
                row.feature_score  = feature
                row.combined_score = combined
                row.play_count     = sum(len(v) for v in track_state_affinities[track_id].values())
                row.updated_at     = datetime.utcnow()
            else:
                db.add(TrackHealthScore(
                    track_id       = track_id,
                    state          = state,
                    behavior_score = behavior,
                    feature_score  = feature,
                    combined_score = combined,
                    play_count     = sum(len(v) for v in track_state_affinities[track_id].values()),
                ))
            updated += 1

    await db.commit()
    logger.info(f"Correlator: updated {updated} track-state scores across {len(track_behavior)} tracks")
    return updated
