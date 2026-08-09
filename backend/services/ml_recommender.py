"""
ML-based recommendation engine for Vitune.

Model: GradientBoostingClassifier
Task:  Binary classification — given (track audio features + current health context),
       predict P(user completes this track).
Label: 1 = completed (>90% played), 0 = skipped/abandoned (ended_at set, not completed)

Why GradientBoosting:
- Learns non-linear feature interactions (e.g. "high energy only on high-recovery days")
- Handles small datasets with regularization (max_depth=3, min_samples_leaf=2)
- Naturally dilutes outliers via subsampling + averaging over 100 trees
- Returns calibrated probabilities suitable for ranking
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Optional

import joblib
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import cross_val_score
from sklearn.utils.class_weight import compute_sample_weight
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Artist, DailySummary, PlaybackEvent, Track, TrackFeedback, TrackHealthScore
from services.correlator import classify_health_state

logger = logging.getLogger(__name__)

MODEL_PATH = os.path.join(os.path.dirname(__file__), "..", "vitune_model.pkl")

# An explicit thumb is a deliberate judgment about the song; an implicit
# completion/skip is circumstantial. Weight feedback samples accordingly.
FEEDBACK_WEIGHT = 5.0

GBM_PARAMS = dict(
    n_estimators=100,
    max_depth=3,
    learning_rate=0.1,
    min_samples_leaf=2,
    subsample=0.8,
    random_state=42,
)

# Named feature dimensions for interpretability
FEATURE_NAMES = [
    # Audio features (8) — describe the sonic character of the track
    "tempo_norm",        # BPM / 200 → 0-1
    "energy",            # RMS energy → 0-1
    "valence",           # positivity proxy → 0-1
    "danceability",      # beat regularity × energy → 0-1
    "acousticness",      # inverse of spectral flatness → 0-1
    "instrumentalness",  # 1 - speechiness → 0-1
    "speechiness",       # zero-crossing rate proxy → 0-1
    "mode",              # 0 = minor, 1 = major
    # Health context (4) — describe your body state today
    "recovery",          # Whoop recovery score / 100
    "strain",            # Whoop strain / 21
    "sleep",             # Whoop sleep performance / 100
    "hrv",               # HRV / 150 (capped)
    # Interaction features (5) — cross-products that capture context-dependent preferences
    "energy_x_recovery",          # do you like high-energy tracks when recovered?
    "acoustic_x_low_recovery",    # do you prefer acoustic when low recovery?
    "tempo_x_strain",             # fast tempo on high-strain days?
    "valence_x_sleep",            # positive mood tracks on good sleep?
    "low_energy_x_low_recovery",  # gentle music on rough days?
    # Behavior features (4) — song identity & listening context.
    # These carry most of the predictive signal (AUC 0.80 alone vs 0.48 for
    # audio+health): how you treated THIS song before predicts how you'll
    # treat it next, in a way sonic character alone cannot.
    "track_completion_rate",      # historical share of plays you finished (LOO in training)
    "track_familiarity",          # play count / 50, capped at 1
    "hour_sin",                   # time of day, cyclical encoding
    "hour_cos",
]


# ---------------------------------------------------------------------------
# Feature engineering
# ---------------------------------------------------------------------------

def _audio_vec(track: Track) -> Optional[list[float]]:
    """
    Normalise a track's audio features into a fixed-length vector.
    Returns None if core features are missing (track not yet analyzed).
    """
    if track.tempo is None or track.energy is None:
        return None
    return [
        min((track.tempo or 0) / 200.0, 1.0),
        track.energy           or 0.0,
        track.valence          or 0.5,
        track.danceability     or 0.5,
        track.acousticness     or 0.5,
        track.instrumentalness or 0.0,
        track.speechiness      or 0.0,
        float(track.mode       or 0),
    ]


def _health_vec(s: DailySummary) -> list[float]:
    """
    Normalise a day's Whoop metrics into a fixed-length vector.
    Missing values default to neutral (0.5 or population mean proxies).
    """
    return [
        (s.recovery_score or 50.0) / 100.0,
        min((s.strain_score or 10.0) / 21.0, 1.0),
        (s.sleep_score     or 50.0) / 100.0,
        min((s.hrv_avg     or 50.0) / 150.0, 1.0),
    ]


def _interaction_vec(audio: list[float], health: list[float]) -> list[float]:
    """
    Pairwise interaction terms.

    These let the model learn context-dependent preferences that neither
    audio features nor health features alone can capture.
    Example: energy × recovery captures whether the user completes
    high-energy tracks specifically on high-recovery days.
    """
    energy       = audio[1]
    acousticness = audio[4]
    tempo_norm   = audio[0]
    valence      = audio[2]
    recovery     = health[0]
    strain       = health[1]
    sleep        = health[2]

    return [
        energy * recovery,
        acousticness * (1.0 - recovery),
        tempo_norm * strain,
        valence * sleep,
        (1.0 - energy) * (1.0 - recovery),
    ]


def _behavior_vec(completion_rate: float, play_count: int, hour: int) -> list[float]:
    """Song-identity and listening-context features."""
    import math
    return [
        completion_rate,
        min(play_count / 50.0, 1.0),
        math.sin(2 * math.pi * hour / 24),
        math.cos(2 * math.pi * hour / 24),
    ]


def build_feature_vector(
    audio: list[float], health: list[float], behavior: list[float]
) -> list[float]:
    """Concatenate audio + health + interactions + behavior into one flat vector."""
    return audio + health + _interaction_vec(audio, health) + behavior


def _label_event(event: PlaybackEvent) -> Optional[int]:
    """
    Label a playback event, or return None to exclude it.

    84% of raw "skips" are <5s plays from rapid playlist browsing — the user
    never heard the song, so those events carry no preference signal.
    - <10s play: excluded (browsing noise, not a decision about the song)
    - history imports used a crude 30s threshold; relabel by listening time:
      10-60s = listened then rejected, 60s+ = chose to keep listening
    - live-polled events keep their accurate >90%-played completed flag
    """
    if event.ended_at is None and not event.completed:
        return None  # outcome unknown (still open)
    if event.ended_at is not None:
        play_secs = (event.ended_at - event.started_at).total_seconds()
        if play_secs < 10:
            return None
        if event.context_type == "history_import":
            return 1 if play_secs >= 60 else 0
        return 1 if event.completed else 0
    return 1  # completed flag set, no end timestamp (recently-played backfill)


# ---------------------------------------------------------------------------
# Training data construction
# ---------------------------------------------------------------------------

async def build_training_data(db: AsyncSession) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Build (X, y, sample_weight) from DB history, rows ordered oldest → newest
    so train_model can do an honest temporal holdout split.

    Two sample sources:
    - Playback events (weight 1.0): implicit signal.
        1 = completed (>90% played / 60s+ for imports), 0 = skipped.
        Events without a known outcome are excluded (see _label_event).
    - Explicit thumb feedback (weight FEEDBACK_WEIGHT): a deliberate
        judgment. 1 = liked, 0 = disliked, paired with that day's health.

    Outlier handling:
    - Gradient Boosting with subsampling naturally dilutes single-event outliers.
      Each tree sees only 80% of the data (subsample=0.8); a single anomalous
      play (calm song during workout) influences at most ~80% of the 100 trees,
      and its contribution is averaged across all trees and boosting rounds.
    - Additionally, min_samples_leaf=2 prevents single-sample leaf nodes,
      further reducing the impact of isolated anomalous plays.
    """
    events    = (await db.execute(select(PlaybackEvent))).scalars().all()
    summaries = {
        s.date: s
        for s in (await db.execute(select(DailySummary))).scalars().all()
    }
    tracks = {t.id: t for t in (await db.execute(select(Track))).scalars().all()}
    feedback_rows = (await db.execute(select(TrackFeedback))).scalars().all()

    # First pass: label events and accumulate per-track completion stats
    labeled: list[tuple] = []
    track_stats: dict[int, list[int]] = {}  # track_id -> [n_completed, n_total]
    for event in events:
        label = _label_event(event)
        if label is None:
            continue
        summary = summaries.get(event.started_at.date())
        if not summary:
            continue  # no health context for this day
        track = tracks.get(event.track_id)
        if not track:
            continue
        audio = _audio_vec(track)
        if audio is None:
            continue  # audio not analyzed yet

        labeled.append((event, track, summary, audio, label))
        stats = track_stats.setdefault(track.id, [0, 0])
        stats[0] += label
        stats[1] += 1

    if not labeled and not feedback_rows:
        empty_X = np.empty((0, len(FEATURE_NAMES)), dtype=np.float32)
        return empty_X, np.empty(0, dtype=np.int32), np.empty(0, dtype=np.float32)

    global_rate = (
        sum(row[4] for row in labeled) / len(labeled) if labeled else 0.5
    )

    # (timestamp, features, label, weight) — merged and time-sorted at the end
    rows: list[tuple] = []

    # Second pass: build feature vectors with leave-one-out completion rate,
    # so the rate for each sample never includes that sample's own label.
    for event, track, summary, audio, label in labeled:
        n_completed, n_total = track_stats[track.id]
        loo_rate = (
            (n_completed - label) / (n_total - 1) if n_total > 1 else global_rate
        )
        health   = _health_vec(summary)
        behavior = _behavior_vec(loo_rate, n_total, event.started_at.hour)
        features = build_feature_vector(audio, health, behavior)
        rows.append((event.started_at, features, label, 1.0))

    # Feedback samples. Completion rate here uses full track stats — the
    # thumb label comes from a different signal than the completion labels,
    # so there is no label leakage.
    for fb in feedback_rows:
        track = tracks.get(fb.track_id)
        if not track:
            continue
        audio = _audio_vec(track)
        if audio is None:
            continue
        summary = summaries.get(fb.date)
        if not summary:
            continue
        n_completed, n_total = track_stats.get(track.id, (0, 0))
        rate = n_completed / n_total if n_total else global_rate
        behavior = _behavior_vec(rate, n_total, fb.created_at.hour)
        features = build_feature_vector(audio, _health_vec(summary), behavior)
        rows.append((fb.created_at, features, 1 if fb.liked else 0, FEEDBACK_WEIGHT))

    rows.sort(key=lambda r: r[0])

    return (
        np.array([r[1] for r in rows], dtype=np.float32),
        np.array([r[2] for r in rows], dtype=np.int32),
        np.array([r[3] for r in rows], dtype=np.float32),
    )


# ---------------------------------------------------------------------------
# Model training
# ---------------------------------------------------------------------------

def train_model(X: np.ndarray, y: np.ndarray, sample_weight: Optional[np.ndarray] = None) -> dict:
    """
    Train GradientBoostingClassifier on (X, y).

    Rows must be time-ordered oldest → newest (build_training_data guarantees
    this) so the temporal holdout metric is honest: train on the first 80% of
    history, evaluate on the most recent 20% — exactly the setting the model
    serves in (predicting the future from the past).

    sample_weight: per-row importance (explicit feedback rows are upweighted).
    Multiplied with balanced class weights so the skip minority still counts.

    Hyperparameters chosen for small-data robustness:
    - max_depth=3:         shallow trees → low variance, prevents overfitting
    - min_samples_leaf=2:  each leaf needs ≥2 samples → resists single outliers
    - subsample=0.8:       stochastic boosting → each tree sees 80% of data,
                           reducing correlation between trees and variance
    - n_estimators=100:    enough trees to smooth predictions without overfitting
    - learning_rate=0.1:   standard; lower = more regularized but slower
    """
    MIN_SAMPLES = 6

    if len(X) < MIN_SAMPLES:
        raise ValueError(
            f"Need at least {MIN_SAMPLES} labeled plays to train "
            f"(completed + skipped). Have {len(X)}."
        )

    n_pos = int(y.sum())
    n_neg = len(y) - n_pos

    if n_pos == 0 or n_neg == 0:
        raise ValueError(
            f"Need both completed (got {n_pos}) and skipped (got {n_neg}) "
            "plays. Only one class present — cannot train."
        )

    if sample_weight is None:
        sample_weight = np.ones(len(y), dtype=np.float32)

    # Temporal holdout AUC — computed before the final fit, on a model that
    # never sees the evaluation window. This is the honest generalization
    # number; k-fold CV leaks future track behavior into training folds and
    # reads high.
    temporal_auc = None
    if len(X) >= 50:
        split = int(len(X) * 0.8)
        y_tr, y_te = y[:split], y[split:]
        if len(set(y_tr.tolist())) == 2 and len(set(y_te.tolist())) == 2:
            holdout = GradientBoostingClassifier(**GBM_PARAMS)
            w_tr = compute_sample_weight("balanced", y_tr) * sample_weight[:split]
            holdout.fit(X[:split], y_tr, sample_weight=w_tr)
            temporal_auc = round(
                float(roc_auc_score(y_te, holdout.predict_proba(X[split:])[:, 1])), 3
            )

    model = GradientBoostingClassifier(**GBM_PARAMS)
    # Balanced class weights compensate for imbalanced labels (many completions, few skips).
    # Each skipped play is upweighted so the model genuinely learns when tracks are abandoned.
    weights = compute_sample_weight("balanced", y) * sample_weight
    model.fit(X, y, sample_weight=weights)

    metrics: dict = {
        "n_samples":  len(X),
        "n_completed": n_pos,
        "n_skipped":   n_neg,
        "trained_at":  datetime.utcnow().isoformat(),
        "feature_importances": dict(zip(FEATURE_NAMES, model.feature_importances_.tolist())),
    }
    if temporal_auc is not None:
        metrics["temporal_auc"] = temporal_auc

    # Cross-validation AUC — kept as a secondary stability check only.
    if len(X) >= 10:
        n_folds = min(5, n_pos, n_neg)
        if n_folds >= 2:
            cv = cross_val_score(model, X, y, cv=n_folds, scoring="roc_auc")
            metrics["cv_auc_mean"] = round(float(cv.mean()), 3)
            metrics["cv_auc_std"]  = round(float(cv.std()),  3)

    return {"model": model, "metrics": metrics}


# ---------------------------------------------------------------------------
# Model persistence
# ---------------------------------------------------------------------------

def save_model(payload: dict, path: str = MODEL_PATH) -> None:
    joblib.dump(payload, path)
    logger.info(f"Model saved → {path}")


def load_model(path: str = MODEL_PATH) -> Optional[dict]:
    if not os.path.exists(path):
        return None
    try:
        return joblib.load(path)
    except Exception as e:
        logger.warning(f"Failed to load model: {e}")
        return None


# ---------------------------------------------------------------------------
# Prediction
# ---------------------------------------------------------------------------

async def predict_recommendations(
    db: AsyncSession,
    health_summary: DailySummary,
    exclude_track_id: Optional[int] = None,
    limit: int = 10,
    state_override: Optional[str] = None,
) -> tuple[list[dict], dict]:
    """
    For every track with audio features, compute:
        final_score = 0.70 × ml_score + 0.30 × rule_score

    ml_score  = P(completion | audio features, today's health context)
                from trained GradientBoostingClassifier
    rule_score = combined_score from TrackHealthScore for the active state
                acts as an informed prior when ML data is sparse

    state_override: when the user explicitly selects a state tab, use that state
                    for TrackHealthScore lookup so each tab shows a different ranking.
                    ML score is still computed from actual health context.

    Explicit feedback adjusts rankings immediately (fast loop) while the
    nightly retrain folds it into the model itself (slow loop):
        thumbs up   → boost, thumbs down → penalty
        same-state feedback counts full, other-state feedback counts half

    If model is not trained: pure rule_score fallback.
    Returns (ranked track list, metadata dict with model info).
    """
    payload       = load_model()
    model         = payload["model"]   if payload else None
    train_metrics = payload["metrics"] if payload else {}

    all_tracks = (
        await db.execute(select(Track).where(Track.tempo.isnot(None)))
    ).scalars().all()

    health       = _health_vec(health_summary)
    auto_state   = max(classify_health_state(health_summary).items(), key=lambda x: x[1])[0]
    health_state = state_override if state_override else auto_state

    # Per-track completion stats (same labeling as training)
    events = (await db.execute(select(PlaybackEvent))).scalars().all()
    track_stats: dict[int, list[int]] = {}
    n_labeled, n_completed_total = 0, 0
    for event in events:
        label = _label_event(event)
        if label is None:
            continue
        stats = track_stats.setdefault(event.track_id, [0, 0])
        stats[0] += label
        stats[1] += 1
        n_labeled += 1
        n_completed_total += label
    global_rate = n_completed_total / n_labeled if n_labeled else 0.5

    # Preload rule scores and artists in bulk (per-track queries are too slow
    # now that the candidate pool is the whole analyzed library)
    rule_scores = {
        r.track_id: float(r.combined_score)
        for r in (
            await db.execute(
                select(TrackHealthScore).where(TrackHealthScore.state == health_state)
            )
        ).scalars().all()
        if r.combined_score is not None
    }
    artists = {a.id: a.name for a in (await db.execute(select(Artist))).scalars().all()}

    # Explicit feedback: net signal per track (same-state full, other half)
    # plus the latest same-state thumb so the UI can show its current position.
    fb_rows = (await db.execute(select(TrackFeedback))).scalars().all()
    fb_rows.sort(key=lambda f: f.created_at)
    fb_net:     dict[int, float] = {}
    fb_current: dict[int, int]   = {}
    for fb in fb_rows:
        delta = 1.0 if fb.liked else -1.0
        if fb.state == health_state:
            fb_net[fb.track_id] = fb_net.get(fb.track_id, 0.0) + delta
            fb_current[fb.track_id] = 1 if fb.liked else -1
        else:
            fb_net[fb.track_id] = fb_net.get(fb.track_id, 0.0) + delta * 0.5

    current_hour = datetime.now().hour

    scored_tracks = []
    feature_rows  = []
    for track in all_tracks:
        if track.id == exclude_track_id:
            continue
        audio = _audio_vec(track)
        if audio is None:
            continue

        n_comp, n_tot = track_stats.get(track.id, (0, 0))
        rate = n_comp / n_tot if n_tot else global_rate
        behavior = _behavior_vec(rate, n_tot, current_hour)

        scored_tracks.append(track)
        feature_rows.append(build_feature_vector(audio, health, behavior))

    # Batch ML scoring: one predict_proba call for the whole library
    if model is not None and feature_rows:
        ml_scores = model.predict_proba(
            np.array(feature_rows, dtype=np.float32)
        )[:, 1]
    else:
        ml_scores = None

    candidates = []
    for i, track in enumerate(scored_tracks):
        rule_score = rule_scores.get(track.id, 0.45)
        ml_score   = float(ml_scores[i]) if ml_scores is not None else None

        if ml_score is not None:
            final_score = 0.70 * ml_score + 0.30 * rule_score
            model_used  = "ml_ensemble"
        else:
            final_score = rule_score
            model_used  = "rule_fallback"

        # Fast feedback loop: a dislike must outweigh a good score so the
        # track actually leaves the list; a like nudges rather than pins.
        net = fb_net.get(track.id, 0.0)
        if net:
            final_score = min(1.0, max(0.0, final_score + max(-0.30, min(0.15, 0.08 * net))))

        candidates.append({
            "track_id":     track.id,
            "track_name":   track.name,
            "artist_name":  artists.get(track.artist_id),
            "final_score":  round(final_score, 4),
            "ml_score":     round(ml_score,    4) if ml_score is not None else None,
            "rule_score":   round(rule_score,  4),
            "model_used":   model_used,
            "feedback":     fb_current.get(track.id, 0),
            "audio_features": {
                "tempo":        track.tempo,
                "energy":       track.energy,
                "valence":      track.valence,
                "danceability": track.danceability,
            },
        })

    candidates.sort(key=lambda x: x["final_score"], reverse=True)

    meta = {
        "state":       health_state,
        "auto_state":  auto_state,
        "model_ready": model is not None,
        "model_used":  "ml_ensemble" if model is not None else "rule_fallback",
        **train_metrics,
    }

    return candidates[:limit], meta
