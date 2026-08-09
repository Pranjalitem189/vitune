from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import SessionLocal, get_db, init_db
from models import Artist, DailySummary, HealthSnapshot, OAuthToken, PlaybackEvent, Track, TrackFeedback, TrackHealthScore
import api.spotify as spotify_api
import api.whoop as whoop_api
from services.poller import poll_spotify
from services.sync import poll_whoop_hr, sync_whoop_daily
from services.correlator import compute_track_state_scores, classify_health_state, STATES
from services.ml_recommender import (
    build_training_data, train_model, save_model, load_model, predict_recommendations
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()

# CSRF protection: map random state string → which service initiated the flow
_oauth_states: dict[str, str] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    logger.info("Database initialised")

    scheduler.add_job(poll_spotify, "interval", seconds=settings.spotify_poll_interval, id="spotify_poll")
    scheduler.add_job(sync_whoop_daily, "cron", hour=2, minute=0, id="whoop_daily")
    scheduler.add_job(_run_correlator, "cron", hour=2, minute=30, id="correlator_daily")
    scheduler.add_job(_run_ml_retrain, "cron", hour=3, minute=0, id="ml_retrain")
    scheduler.start()
    logger.info("Scheduler started — Spotify every 30s, Whoop 2am, Correlator 2:30am, ML retrain 3am")

    yield

    scheduler.shutdown()
    logger.info("Scheduler stopped")


app = FastAPI(title="Vitune API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------

@app.get("/auth/spotify", summary="Start Spotify OAuth flow")
async def spotify_auth():
    state = secrets.token_urlsafe(16)
    _oauth_states[state] = "spotify"
    return RedirectResponse(spotify_api.get_auth_url(state))


@app.get("/auth/spotify/callback", summary="Spotify OAuth callback")
async def spotify_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    if state not in _oauth_states:
        raise HTTPException(400, "Invalid OAuth state — possible CSRF")
    _oauth_states.pop(state)

    await spotify_api.exchange_code(code, db)

    # Backfill the last 50 played tracks + create PlaybackEvent records
    items = await spotify_api.get_recently_played(db, limit=50)
    events_created = 0
    for item in items:
        track_data = item.get("track")
        played_at  = item.get("played_at")
        if not track_data or not track_data.get("id") or not played_at:
            continue
        try:
            track = await spotify_api.upsert_track(track_data, db)
            played_dt = datetime.fromisoformat(played_at.replace("Z", "+00:00")).replace(tzinfo=None)
            # Only insert if no event already exists at this timestamp
            existing = (await db.execute(
                select(PlaybackEvent).where(
                    PlaybackEvent.track_id == track.id,
                    PlaybackEvent.started_at == played_dt,
                )
            )).scalar_one_or_none()
            if not existing:
                db.add(PlaybackEvent(
                    track_id   = track.id,
                    started_at = played_dt,
                    completed  = True,
                    context_type = item.get("context", {}).get("type") if item.get("context") else None,
                    context_uri  = item.get("context", {}).get("uri")  if item.get("context") else None,
                ))
                events_created += 1
        except Exception as e:
            logger.warning(f"Skipped backfill track: {track_data.get('name')} — {e}")

    await db.commit()
    logger.info(f"Spotify connected — backfilled {events_created} playback events")
    return RedirectResponse(f"{settings.frontend_url}?spotify=connected")


@app.get("/auth/whoop", summary="Start Whoop OAuth flow")
async def whoop_auth():
    state = secrets.token_urlsafe(16)
    _oauth_states[state] = "whoop"
    return RedirectResponse(whoop_api.get_auth_url(state))


@app.get("/auth/whoop/callback", summary="Whoop OAuth callback")
async def whoop_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    if state not in _oauth_states:
        raise HTTPException(400, "Invalid OAuth state — possible CSRF")
    _oauth_states.pop(state)

    await whoop_api.exchange_code(code, db)

    # Run an immediate daily sync so data appears right away
    async with SessionLocal() as sync_db:
        await whoop_api.sync_daily_data(sync_db)

    logger.info("Whoop connected — initial daily sync complete")
    return RedirectResponse(f"{settings.frontend_url}?whoop=connected")


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@app.get("/api/status", summary="Connection status + live snapshot")
async def get_status(db: AsyncSession = Depends(get_db)):
    spotify_row = (await db.execute(select(OAuthToken).where(OAuthToken.service == "spotify"))).scalar_one_or_none()
    whoop_row = (await db.execute(select(OAuthToken).where(OAuthToken.service == "whoop"))).scalar_one_or_none()

    # Latest open playback event = currently playing
    event_row = (
        await db.execute(select(PlaybackEvent).order_by(desc(PlaybackEvent.started_at)).limit(1))
    ).scalar_one_or_none()

    daily_row = (
        await db.execute(select(DailySummary).order_by(desc(DailySummary.date)).limit(1))
    ).scalar_one_or_none()

    currently_playing = None
    if event_row and event_row.ended_at is None:
        track = await db.get(Track, event_row.track_id)
        artist = await db.get(Artist, track.artist_id) if track and track.artist_id else None
        currently_playing = {
            "track_name": track.name if track else None,
            "artist_name": artist.name if artist else None,
            "album_name": track.album_name if track else None,
            "started_at": event_row.started_at.isoformat(),
            "progress_ms": event_row.progress_ms,
            "duration_ms": track.duration_ms if track else None,
            "audio_features": {
                "tempo": track.tempo,
                "energy": track.energy,
                "valence": track.valence,
                "danceability": track.danceability,
            } if track else None,
        }

    current_state = None
    if daily_row:
        affinities = classify_health_state(daily_row)
        dominant = max(affinities.items(), key=lambda x: x[1])
        current_state = {
            "state": dominant[0],
            "score": round(dominant[1], 3),
            "scores": {k: round(v, 3) for k, v in affinities.items()},
        }

    return {
        "spotify_connected": spotify_row is not None,
        "whoop_connected": whoop_row is not None,
        "currently_playing": currently_playing,
        "latest_health": {
            "timestamp": str(daily_row.date),
            "heart_rate": daily_row.rhr,
            "hrv": daily_row.hrv_avg,
            "respiratory_rate": None,
            "recovery_score": daily_row.recovery_score,
            "strain_score": daily_row.strain_score,
            "sleep_score": daily_row.sleep_score,
        } if daily_row else None,
        "current_state": current_state,
        "scheduler_running": scheduler.running,
    }


# ---------------------------------------------------------------------------
# Playback history
# ---------------------------------------------------------------------------

@app.get("/api/playback/recent", summary="Recent listening history with audio features")
async def get_recent_playback(limit: int = 20, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(PlaybackEvent).order_by(desc(PlaybackEvent.started_at)).limit(limit)
        )
    ).scalars().all()

    result = []
    for event in rows:
        track = await db.get(Track, event.track_id)
        artist = await db.get(Artist, track.artist_id) if track and track.artist_id else None
        result.append({
            "id": event.id,
            "track_name": track.name if track else None,
            "artist_name": artist.name if artist else None,
            "album_name": track.album_name if track else None,
            "started_at": event.started_at.isoformat(),
            "ended_at": event.ended_at.isoformat() if event.ended_at else None,
            "completed": event.completed,
            "context_type": event.context_type,
            "audio_features": {
                "tempo": track.tempo,
                "energy": track.energy,
                "valence": track.valence,
                "danceability": track.danceability,
                "acousticness": track.acousticness,
                "instrumentalness": track.instrumentalness,
                "loudness": track.loudness,
                "speechiness": track.speechiness,
            } if track else None,
        })
    return result


# ---------------------------------------------------------------------------
# Health data
# ---------------------------------------------------------------------------

@app.get("/api/health/snapshots", summary="Heart rate timeline")
async def get_health_snapshots(hours: int = 24, db: AsyncSession = Depends(get_db)):
    since = datetime.utcnow() - timedelta(hours=hours)
    rows = (
        await db.execute(
            select(HealthSnapshot)
            .where(HealthSnapshot.timestamp >= since)
            .order_by(HealthSnapshot.timestamp)
        )
    ).scalars().all()

    return [
        {
            "timestamp": s.timestamp.isoformat(),
            "heart_rate": s.heart_rate,
            "hrv": s.hrv,
            "respiratory_rate": s.respiratory_rate,
            "spo2": s.spo2,
        }
        for s in rows
    ]


@app.get("/api/health/daily", summary="Daily recovery, strain, sleep summaries")
async def get_daily_summaries(days: int = 30, db: AsyncSession = Depends(get_db)):
    since = datetime.utcnow().date() - timedelta(days=days)
    rows = (
        await db.execute(
            select(DailySummary)
            .where(DailySummary.date >= since)
            .order_by(desc(DailySummary.date))
        )
    ).scalars().all()

    # Per-day play counts across the whole window (not just recent events)
    count_rows = (
        await db.execute(
            select(func.date(PlaybackEvent.started_at), func.count(PlaybackEvent.id))
            .where(PlaybackEvent.started_at >= datetime.combine(since, datetime.min.time()))
            .group_by(func.date(PlaybackEvent.started_at))
        )
    ).all()
    play_counts = {str(d): c for d, c in count_rows}

    return [
        {
            "date": str(s.date),
            "recovery_score": s.recovery_score,
            "strain_score": s.strain_score,
            "sleep_score": s.sleep_score,
            "sleep_duration_hours": round(s.sleep_duration_ms / 3_600_000, 2) if s.sleep_duration_ms else None,
            "sleep_efficiency": s.sleep_efficiency,
            "rhr": s.rhr,
            "hrv_avg": s.hrv_avg,
            "spo2": s.spo2,
            "deep_sleep_hours": round(s.deep_sleep_ms / 3_600_000, 2) if s.deep_sleep_ms else None,
            "rem_sleep_hours": round(s.rem_sleep_ms / 3_600_000, 2) if s.rem_sleep_ms else None,
            "songs_played": play_counts.get(str(s.date), 0),
            "state": max(classify_health_state(s).items(), key=lambda x: x[1])[0],
        }
        for s in rows
    ]


# ---------------------------------------------------------------------------
# Insights — Phase 2
# ---------------------------------------------------------------------------

async def _run_correlator():
    async with SessionLocal() as db:
        await compute_track_state_scores(db)


async def _run_ml_retrain():
    """
    Nightly retrain: the model continuously learns from every new day of
    plays and every thumb of feedback, without manual intervention.
    Runs at 3am, after the Whoop sync (2am) and correlator (2:30am), so it
    trains against the freshest health context.
    """
    async with SessionLocal() as db:
        try:
            X, y, w = await build_training_data(db)
            if len(X) < 6:
                logger.info(f"Nightly ML retrain skipped — only {len(X)} labeled samples")
                return
            result = train_model(X, y, w)
            save_model(result)
            m = result["metrics"]
            logger.info(
                f"Nightly ML retrain done — {m['n_samples']} samples, "
                f"temporal AUC {m.get('temporal_auc', 'n/a')}"
            )
        except Exception as e:
            logger.warning(f"Nightly ML retrain failed: {e}")


@app.post("/api/whoop/sync", summary="Pull full Whoop history (all available data)")
async def whoop_full_sync():
    async with SessionLocal() as db:
        await whoop_api.sync_daily_data(db)
    return {"status": "ok", "message": "Whoop full history sync complete"}


@app.post("/api/insights/run", summary="Manually trigger correlation engine")
async def run_correlator(db: AsyncSession = Depends(get_db)):
    updated = await compute_track_state_scores(db)
    return {"status": "ok", "rows_updated": updated}


@app.get("/api/insights/top-tracks", summary="Top tracks for a health state")
async def top_tracks_for_state(
    state: str = Query(..., description="focus | energized | recovery | sleep | calm"),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    if state not in STATES:
        raise HTTPException(400, f"state must be one of: {', '.join(STATES)}")

    rows = (
        await db.execute(
            select(TrackHealthScore)
            .where(TrackHealthScore.state == state)
            .order_by(TrackHealthScore.combined_score.desc())
            .limit(limit)
        )
    ).scalars().all()

    result = []
    for row in rows:
        track = await db.get(Track, row.track_id)
        artist = await db.get(Artist, track.artist_id) if track and track.artist_id else None
        result.append({
            "track_name":      track.name if track else None,
            "artist_name":     artist.name if artist else None,
            "combined_score":  row.combined_score,
            "behavior_score":  row.behavior_score,
            "feature_score":   row.feature_score,
            "play_count":      row.play_count,
            "audio_features": {
                "tempo":       track.tempo,
                "energy":      track.energy,
                "valence":     track.valence,
                "danceability": track.danceability,
            } if track else None,
        })
    return result


@app.get("/api/insights/summary", summary="Your listening profile across all states")
async def insights_summary(db: AsyncSession = Depends(get_db)):
    summary = {}
    for state in STATES:
        top = (
            await db.execute(
                select(TrackHealthScore)
                .where(TrackHealthScore.state == state)
                .order_by(TrackHealthScore.combined_score.desc())
                .limit(3)
            )
        ).scalars().all()

        tracks_out = []
        for row in top:
            track = await db.get(Track, row.track_id)
            artist = await db.get(Artist, track.artist_id) if track and track.artist_id else None
            tracks_out.append({
                "track_name":  track.name if track else None,
                "artist_name": artist.name if artist else None,
                "score":       row.combined_score,
            })

        summary[state] = {
            "top_tracks":  tracks_out,
            "total_scored": (
                await db.execute(
                    select(TrackHealthScore).where(TrackHealthScore.state == state)
                )
            ).scalars().all().__len__(),
        }
    return summary


@app.get("/api/insights/tracks", summary="All played tracks with features and dominant state")
async def get_insight_tracks(db: AsyncSession = Depends(get_db)):
    # Bulk queries — the per-track version was ~9,000 queries for 3,000 tracks
    play_counts = dict(
        (
            await db.execute(
                select(PlaybackEvent.track_id, func.count(PlaybackEvent.id))
                .group_by(PlaybackEvent.track_id)
            )
        ).all()
    )

    tracks = (
        await db.execute(
            select(Track).where(Track.id.in_(play_counts.keys()), Track.energy.isnot(None))
        )
    ).scalars().all()

    artists = {a.id: a.name for a in (await db.execute(select(Artist))).scalars().all()}

    best_scores: dict = {}
    for r in (await db.execute(select(TrackHealthScore))).scalars().all():
        if r.combined_score is None:
            continue
        cur = best_scores.get(r.track_id)
        if cur is None or r.combined_score > cur.combined_score:
            best_scores[r.track_id] = r

    return [
        {
            "track_id":      t.id,
            "track_name":    t.name,
            "artist_name":   artists.get(t.artist_id),
            "tempo":         t.tempo,
            "energy":        t.energy,
            "valence":       t.valence,
            "danceability":  t.danceability,
            "acousticness":  t.acousticness,
            "dominant_state": best_scores[t.id].state if t.id in best_scores else None,
            "state_score":   best_scores[t.id].combined_score if t.id in best_scores else None,
            "play_count":    play_counts.get(t.id, 0),
        }
        for t in tracks
    ]


# ---------------------------------------------------------------------------
# Recommendations — Phase 4 (ML-based)
# ---------------------------------------------------------------------------

@app.post("/api/ml/train", summary="Train the ML recommendation model on historical data")
async def ml_train(db: AsyncSession = Depends(get_db)):
    """
    Builds training data from (playback_events × daily_summaries) plus
    explicit thumb feedback, trains a GradientBoostingClassifier, saves to disk.
    Also runs automatically every night at 3am.
    """
    X, y, w = await build_training_data(db)

    if len(X) == 0:
        raise HTTPException(422, "No labeled training samples found. Need plays with known outcomes (completed or skipped) that overlap with Whoop health data.")

    try:
        result = train_model(X, y, w)
    except ValueError as e:
        raise HTTPException(422, str(e))

    save_model(result)
    return {
        "status": "trained",
        "metrics": result["metrics"],
    }


@app.get("/api/ml/status", summary="Check if ML model is trained and its metrics")
async def ml_status():
    payload = load_model()
    if not payload:
        return {"model_ready": False, "message": "Model not trained yet. POST /api/ml/train to train."}
    return {
        "model_ready": True,
        "metrics": payload.get("metrics", {}),
    }


@app.get("/api/recommendations", summary="ML-powered track recommendations for current health state")
async def recommendations(
    state: Optional[str] = Query(None, description="Override state: focus|energized|recovery|sleep|calm"),
    limit: int = Query(10, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
):
    # On-demand refresh: pull the newest Whoop page so today's recovery,
    # strain-so-far, and last night's sleep are current at request time.
    # Best-effort — if Whoop is unreachable, serve from last-known state.
    try:
        async with SessionLocal() as sync_db:
            await whoop_api.sync_daily_data(sync_db, full=False)
    except Exception as e:
        logger.warning(f"On-demand Whoop refresh failed, using cached state: {e}")

    # Get the most recent daily summary for health context
    daily_row = (
        await db.execute(select(DailySummary).order_by(desc(DailySummary.date)).limit(1))
    ).scalar_one_or_none()

    if not daily_row:
        raise HTTPException(422, "No Whoop health data available. Connect Whoop first.")

    # Exclude currently playing track
    exclude_id = None
    event_row = (
        await db.execute(select(PlaybackEvent).order_by(desc(PlaybackEvent.started_at)).limit(1))
    ).scalar_one_or_none()
    if event_row and event_row.ended_at is None:
        exclude_id = event_row.track_id

    tracks, meta = await predict_recommendations(
        db, daily_row,
        exclude_track_id=exclude_id,
        limit=limit,
        state_override=state if state and state in STATES else None,
    )

    return {
        "state":       meta.get("state"),
        "auto_state":  meta.get("auto_state"),
        "model_used":  meta.get("model_used"),
        "model_ready": meta.get("model_ready"),
        "track_count": len(tracks),
        "tracks":      tracks,
        "training_info": {
            k: v for k, v in meta.items()
            if k in ("n_samples", "n_completed", "n_skipped", "temporal_auc", "cv_auc_mean", "cv_auc_std")
        },
    }


# ---------------------------------------------------------------------------
# Feedback — Phase 5 (active learning)
# ---------------------------------------------------------------------------

class FeedbackIn(BaseModel):
    track_id: int
    liked: bool


@app.post("/api/feedback", summary="Thumbs up/down on a track for the current health state")
async def submit_feedback(payload: FeedbackIn, db: AsyncSession = Depends(get_db)):
    """
    Records explicit feedback tied to the health state active right now.
    Tapping the same thumb again removes it (toggle). Feedback immediately
    boosts/penalizes rankings and is folded into the model at the 3am retrain
    as a high-weight training sample.
    """
    track = await db.get(Track, payload.track_id)
    if not track:
        raise HTTPException(404, f"Track {payload.track_id} not found")

    daily_row = (
        await db.execute(select(DailySummary).order_by(desc(DailySummary.date)).limit(1))
    ).scalar_one_or_none()
    if not daily_row:
        raise HTTPException(422, "No health data available — cannot attribute feedback to a state.")
    state = max(classify_health_state(daily_row).items(), key=lambda x: x[1])[0]

    today = date.today()
    existing = (
        await db.execute(
            select(TrackFeedback).where(
                TrackFeedback.track_id == payload.track_id,
                TrackFeedback.state == state,
                TrackFeedback.date == today,
            )
        )
    ).scalar_one_or_none()

    if existing:
        if existing.liked == payload.liked:
            await db.delete(existing)
            await db.commit()
            return {"status": "removed", "state": state, "feedback": 0}
        existing.liked = payload.liked
        existing.created_at = datetime.utcnow()
        await db.commit()
        return {"status": "updated", "state": state, "feedback": 1 if payload.liked else -1}

    db.add(TrackFeedback(track_id=payload.track_id, state=state, liked=payload.liked, date=today))
    await db.commit()
    return {"status": "recorded", "state": state, "feedback": 1 if payload.liked else -1}


# ---------------------------------------------------------------------------
# Weekly Wrapped — Phase 6
# ---------------------------------------------------------------------------

def _avg(values):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


@app.get("/api/wrapped/weekly", summary="Your week in body + music — data for the Wrapped story")
async def weekly_wrapped(db: AsyncSession = Depends(get_db)):
    """
    Computes the last 7 days (and the 7 before, for deltas):
    listening volume, top tracks/artists, discoveries, body-state breakdown,
    the sonic character of the week, and a body × music insight.
    """
    from collections import Counter
    from services.ml_recommender import _label_event

    today = date.today()
    week_start = today - timedelta(days=6)
    prev_start = week_start - timedelta(days=7)

    since = datetime.combine(prev_start, datetime.min.time())
    events = (
        await db.execute(select(PlaybackEvent).where(PlaybackEvent.started_at >= since))
    ).scalars().all()

    track_ids = {e.track_id for e in events}
    tracks = {
        t.id: t
        for t in (
            await db.execute(select(Track).where(Track.id.in_(track_ids)))
        ).scalars().all()
    } if track_ids else {}
    artists = {a.id: a.name for a in (await db.execute(select(Artist))).scalars().all()}
    summaries = {
        s.date: s
        for s in (
            await db.execute(select(DailySummary).where(DailySummary.date >= prev_start))
        ).scalars().all()
    }

    def play_secs(e: PlaybackEvent):
        if e.ended_at:
            return (e.ended_at - e.started_at).total_seconds()
        return None

    def meaningful(e: PlaybackEvent) -> bool:
        s = play_secs(e)
        return s is None or s >= 10  # drop <10s browsing noise

    this_week = [e for e in events if e.started_at.date() >= week_start and meaningful(e)]
    prev_week = [e for e in events if e.started_at.date() < week_start and meaningful(e)]

    if not this_week and not any(d in summaries for d in (week_start + timedelta(days=i) for i in range(7))):
        return {"has_data": False}

    # --- listening volume ---------------------------------------------------
    minutes = 0.0
    for e in this_week:
        s = play_secs(e)
        if s and s > 0:
            minutes += s / 60
        elif e.completed:
            t = tracks.get(e.track_id)
            if t and t.duration_ms:
                minutes += t.duration_ms / 60000

    def completion_rate(evts):
        labels = [l for l in (_label_event(e) for e in evts) if l is not None]
        return round(sum(labels) / len(labels), 3) if labels else None

    # new discoveries: first-ever play falls inside this week
    firsts = dict(
        (
            await db.execute(
                select(PlaybackEvent.track_id, func.min(PlaybackEvent.started_at))
                .where(PlaybackEvent.track_id.in_({e.track_id for e in this_week} or {0}))
                .group_by(PlaybackEvent.track_id)
            )
        ).all()
    ) if this_week else {}
    new_tracks = sum(1 for first in firsts.values() if first.date() >= week_start)

    track_counts = Counter(e.track_id for e in this_week)
    top_tracks = [
        {
            "name":   tracks[tid].name,
            "artist": artists.get(tracks[tid].artist_id),
            "plays":  n,
        }
        for tid, n in track_counts.most_common(3)
        if tid in tracks
    ]
    artist_counts = Counter(
        tracks[e.track_id].artist_id
        for e in this_week
        if e.track_id in tracks and tracks[e.track_id].artist_id
    )
    top_artist = None
    if artist_counts:
        aid, n = artist_counts.most_common(1)[0]
        top_artist = {"name": artists.get(aid), "plays": n}

    # --- body week ------------------------------------------------------------
    days = []
    for i in range(7):
        d = week_start + timedelta(days=i)
        s = summaries.get(d)
        day_events = [e for e in this_week if e.started_at.date() == d]
        energies = [
            tracks[e.track_id].energy
            for e in day_events
            if e.track_id in tracks and tracks[e.track_id].energy is not None
        ]
        days.append({
            "date":       d.isoformat(),
            "weekday":    d.strftime("%a"),
            "state":      max(classify_health_state(s).items(), key=lambda x: x[1])[0] if s else None,
            "recovery":   s.recovery_score if s else None,
            "plays":      len(day_events),
            "avg_energy": _avg(energies),
        })

    state_days = Counter(d["state"] for d in days if d["state"])
    dominant_state = state_days.most_common(1)[0][0] if state_days else None

    def health_avg(start_d, end_d):
        rows = [summaries[start_d + timedelta(days=i)] for i in range((end_d - start_d).days + 1)
                if (start_d + timedelta(days=i)) in summaries]
        return {
            "recovery": _avg([r.recovery_score for r in rows]),
            "sleep":    _avg([r.sleep_score for r in rows]),
            "strain":   _avg([r.strain_score for r in rows]),
            "hrv":      _avg([r.hrv_avg for r in rows]),
        }

    best_day = max((d for d in days if d["recovery"] is not None), key=lambda d: d["recovery"], default=None)

    # --- sound of the week -----------------------------------------------------
    def audio_avg(evts):
        feats = [tracks[e.track_id] for e in evts if e.track_id in tracks]
        return {
            "energy":  _avg([t.energy for t in feats]),
            "valence": _avg([t.valence for t in feats]),
            "tempo":   _avg([t.tempo for t in feats]),
        }

    sound, sound_prev = audio_avg(this_week), audio_avg(prev_week)

    vibe = None
    if sound["energy"] is not None and sound["valence"] is not None:
        e_hi, v_hi = sound["energy"] >= 0.55, sound["valence"] >= 0.5
        vibe = ("bright & euphoric" if e_hi and v_hi else
                "dark & driven"     if e_hi else
                "warm & mellow"     if v_hi else
                "quiet & introspective")

    # insight: does your music run hotter on recovered days?
    rec_days = [d for d in days if d["recovery"] is not None and d["avg_energy"] is not None]
    energy_shift_pct = None
    if len(rec_days) >= 4:
        med = sorted(d["recovery"] for d in rec_days)[len(rec_days) // 2]
        hi = _avg([d["avg_energy"] for d in rec_days if d["recovery"] >= med])
        lo = _avg([d["avg_energy"] for d in rec_days if d["recovery"] < med])
        if hi is not None and lo is not None and lo > 0:
            energy_shift_pct = round((hi - lo) / lo * 100)

    return {
        "has_data": True,
        "range": {"start": week_start.isoformat(), "end": today.isoformat()},
        "listening": {
            "plays":            len(this_week),
            "minutes":          round(minutes),
            "unique_tracks":    len({e.track_id for e in this_week}),
            "unique_artists":   len(artist_counts),
            "new_tracks":       new_tracks,
            "completion_rate":      completion_rate(this_week),
            "completion_rate_prev": completion_rate(prev_week),
            "top_tracks":       top_tracks,
            "top_artist":       top_artist,
        },
        "body": {
            "state_days":     dict(state_days),
            "dominant_state": dominant_state,
            "avg":            health_avg(week_start, today),
            "prev_avg":       health_avg(prev_start, week_start - timedelta(days=1)),
            "best_day":       best_day,
        },
        "sound": {
            **sound,
            "prev": sound_prev,
            "vibe": vibe,
            "energy_shift_pct": energy_shift_pct,
        },
        "days": days,
    }
