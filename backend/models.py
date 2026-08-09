from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service: Mapped[str] = mapped_column(String, unique=True)  # "spotify" or "whoop"
    access_token: Mapped[str] = mapped_column(Text)
    refresh_token: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    scope: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Artist(Base):
    __tablename__ = "artists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    spotify_id: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    genres: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON array

    tracks: Mapped[List[Track]] = relationship(back_populates="artist")


class Track(Base):
    __tablename__ = "tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    spotify_id: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    artist_id: Mapped[Optional[int]] = mapped_column(ForeignKey("artists.id"), nullable=True)
    album_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    preview_url: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Spotify audio features
    tempo: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    energy: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    valence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    danceability: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    acousticness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    instrumentalness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    loudness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    speechiness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    liveness: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mode: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    key: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    time_signature: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    artist: Mapped[Optional[Artist]] = relationship(back_populates="tracks")
    playback_events: Mapped[List[PlaybackEvent]] = relationship(back_populates="track")


class PlaybackEvent(Base):
    __tablename__ = "playback_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    progress_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    context_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)  # playlist / album / artist
    context_uri: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    track: Mapped[Track] = relationship(back_populates="playback_events")


class HealthSnapshot(Base):
    """One row per heart rate reading — polled from Whoop every 5 minutes."""

    __tablename__ = "health_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, unique=True)
    heart_rate: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    hrv: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    respiratory_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    spo2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String, default="whoop")


class DailySummary(Base):
    """One row per day — recovery, strain, sleep pulled nightly from Whoop."""

    __tablename__ = "daily_summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date] = mapped_column(Date, unique=True)
    recovery_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    strain_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sleep_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sleep_duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sleep_efficiency: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rhr: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    hrv_avg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    spo2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    deep_sleep_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    rem_sleep_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    light_sleep_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class TrackFeedback(Base):
    """
    Explicit thumbs up/down on a recommended track, captured with the health
    state active at the time. One row per (track, state, day) — tapping the
    same thumb twice in a day removes the row (toggle off).

    Used two ways:
    - Training: high-weight samples (explicit signal ≫ implicit completion)
    - Serving: immediate boost/penalty on rankings before the next retrain
    """

    __tablename__ = "track_feedback"
    __table_args__ = (UniqueConstraint("track_id", "state", "date", name="uq_feedback_track_state_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"))
    state: Mapped[str] = mapped_column(String)  # health state when feedback was given
    liked: Mapped[bool] = mapped_column(Boolean)
    date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    track: Mapped[Track] = relationship()


class TrackHealthScore(Base):
    """
    One row per (track, state) — computed by the correlator.
    Stores how strongly a track is associated with each health state.
    """

    __tablename__ = "track_health_scores"
    __table_args__ = (UniqueConstraint("track_id", "state", name="uq_track_state"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id"))
    state: Mapped[str] = mapped_column(String)  # focus / energized / recovery / sleep / calm

    # Behavioral: how often played when this state was dominant (0–1)
    behavior_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Acoustic: how well the track's features match the state's ideal profile (0–1)
    feature_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Blended final score (0–1)
    combined_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    play_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    track: Mapped[Track] = relationship()
