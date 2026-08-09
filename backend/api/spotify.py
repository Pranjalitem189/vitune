from __future__ import annotations

import base64
import json
import logging
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import Artist, OAuthToken, PlaybackEvent, Track
from services.audio_analysis import analyze_track

logger = logging.getLogger(__name__)

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_BASE = "https://api.spotify.com/v1"
SPOTIFY_SCOPES = "user-read-currently-playing user-read-recently-played user-read-playback-state"


def get_auth_url(state: str) -> str:
    params = {
        "client_id": settings.spotify_client_id,
        "response_type": "code",
        "redirect_uri": settings.spotify_redirect_uri,
        "scope": SPOTIFY_SCOPES,
        "state": state,
    }
    return f"{SPOTIFY_AUTH_URL}?{urlencode(params)}"


async def exchange_code(code: str, db: AsyncSession) -> OAuthToken:
    credentials = base64.b64encode(
        f"{settings.spotify_client_id}:{settings.spotify_client_secret}".encode()
    ).decode()

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            SPOTIFY_TOKEN_URL,
            headers={"Authorization": f"Basic {credentials}"},
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.spotify_redirect_uri,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    result = await db.execute(select(OAuthToken).where(OAuthToken.service == "spotify"))
    token = result.scalar_one_or_none()

    if token:
        token.access_token = data["access_token"]
        token.refresh_token = data["refresh_token"]
        token.expires_at = datetime.utcnow() + timedelta(seconds=data["expires_in"])
        token.scope = data.get("scope")
        token.updated_at = datetime.utcnow()
    else:
        token = OAuthToken(
            service="spotify",
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            expires_at=datetime.utcnow() + timedelta(seconds=data["expires_in"]),
            scope=data.get("scope"),
        )
        db.add(token)

    await db.commit()
    return token


async def get_valid_token(db: AsyncSession) -> Optional[str]:
    result = await db.execute(select(OAuthToken).where(OAuthToken.service == "spotify"))
    token = result.scalar_one_or_none()
    if not token:
        return None
    if datetime.utcnow() >= token.expires_at - timedelta(seconds=60):
        token = await _refresh_token(token, db)
    return token.access_token


async def _refresh_token(token: OAuthToken, db: AsyncSession) -> OAuthToken:
    credentials = base64.b64encode(
        f"{settings.spotify_client_id}:{settings.spotify_client_secret}".encode()
    ).decode()

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            SPOTIFY_TOKEN_URL,
            headers={"Authorization": f"Basic {credentials}"},
            data={"grant_type": "refresh_token", "refresh_token": token.refresh_token},
        )
        resp.raise_for_status()
        data = resp.json()

    token.access_token = data["access_token"]
    token.expires_at = datetime.utcnow() + timedelta(seconds=data["expires_in"])
    if "refresh_token" in data:
        token.refresh_token = data["refresh_token"]
    token.updated_at = datetime.utcnow()

    await db.commit()
    return token


async def get_currently_playing(db: AsyncSession) -> Optional[dict]:
    access_token = await get_valid_token(db)
    if not access_token:
        return None

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{SPOTIFY_API_BASE}/me/player/currently-playing",
            headers={"Authorization": f"Bearer {access_token}"},
        )

    # 204 = nothing playing, 202 = processing
    if resp.status_code in (204, 202):
        return None
    resp.raise_for_status()

    data = resp.json()
    if not data or data.get("currently_playing_type") != "track":
        return None
    return data


async def get_audio_features(track_id: str, access_token: str) -> Optional[dict]:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{SPOTIFY_API_BASE}/audio-features/{track_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
    if resp.status_code in (403, 404):
        # 403 = Spotify deprecated audio-features for apps created after Nov 2023
        return None
    resp.raise_for_status()
    return resp.json()


async def get_artist_data(artist_id: str, access_token: str) -> Optional[dict]:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{SPOTIFY_API_BASE}/artists/{artist_id}",
            headers={"Authorization": f"Bearer {access_token}"},
        )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


async def get_recently_played(db: AsyncSession, limit: int = 50) -> list:
    access_token = await get_valid_token(db)
    if not access_token:
        return []

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{SPOTIFY_API_BASE}/me/player/recently-played",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"limit": limit},
        )
    resp.raise_for_status()
    return resp.json().get("items", [])


async def upsert_track(spotify_track: dict, db: AsyncSession) -> Track:
    """Insert or return existing track, fetching audio features + artist genres on first seen."""
    spotify_id = spotify_track["id"]

    result = await db.execute(select(Track).where(Track.spotify_id == spotify_id))
    track = result.scalar_one_or_none()
    if track:
        return track

    access_token = await get_valid_token(db)

    # Upsert artist
    raw_artist = spotify_track["artists"][0]
    result = await db.execute(select(Artist).where(Artist.spotify_id == raw_artist["id"]))
    artist = result.scalar_one_or_none()

    if not artist:
        artist_data = await get_artist_data(raw_artist["id"], access_token) if access_token else None
        artist = Artist(
            spotify_id=raw_artist["id"],
            name=raw_artist["name"],
            genres=json.dumps(artist_data.get("genres", [])) if artist_data else "[]",
        )
        db.add(artist)
        await db.flush()  # get artist.id without committing

    # Try Spotify audio features first; fall back to local librosa analysis
    features = await get_audio_features(spotify_id, access_token) if access_token else None

    if not features:
        logger.info(f"Running local audio analysis for: {spotify_track['name']}")
        features = await analyze_track(
            track_name=spotify_track["name"],
            artist_name=spotify_track["artists"][0]["name"],
            preview_url=spotify_track.get("preview_url"),
        )

    track = Track(
        spotify_id=spotify_id,
        name=spotify_track["name"],
        artist_id=artist.id,
        album_name=spotify_track.get("album", {}).get("name"),
        duration_ms=spotify_track.get("duration_ms"),
        preview_url=spotify_track.get("preview_url"),
        tempo=features.get("tempo") if features else None,
        energy=features.get("energy") if features else None,
        valence=features.get("valence") if features else None,
        danceability=features.get("danceability") if features else None,
        acousticness=features.get("acousticness") if features else None,
        instrumentalness=features.get("instrumentalness") if features else None,
        loudness=features.get("loudness") if features else None,
        speechiness=features.get("speechiness") if features else None,
        liveness=features.get("liveness") if features else None,
        mode=features.get("mode") if features else None,
        key=features.get("key") if features else None,
        time_signature=features.get("time_signature") if features else None,
    )
    db.add(track)
    await db.commit()
    await db.refresh(track)
    return track
