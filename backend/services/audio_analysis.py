from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"


async def analyze_track(track_name: str, artist_name: str, preview_url: Optional[str]) -> Optional[dict]:
    """
    Get audio features for a track.
    Tries Spotify preview URL first; falls back to iTunes Search API.
    Result is cached in the DB — never called twice for the same track.
    """
    if preview_url:
        features = await _analyze_from_url(preview_url)
        if features:
            return features

    return await _analyze_from_itunes(track_name, artist_name)


async def _analyze_from_itunes(track_name: str, artist_name: str) -> Optional[dict]:
    """
    Search iTunes for a 30s preview clip and run librosa on it.
    Tries country=IN first (Indian + Western), then falls back to US store.
    Free official Apple API — no key, no auth, no rate-limit issues at our scale.
    """
    try:
        preview_url = await _itunes_preview_url(track_name, artist_name, country="IN")
        if not preview_url:
            preview_url = await _itunes_preview_url(track_name, artist_name, country="US")
        if not preview_url:
            logger.warning(f"iTunes: no preview found for '{track_name}'")
            return None

        logger.info(f"iTunes preview found for: {track_name}")
        return await _analyze_from_url(preview_url)

    except Exception as e:
        logger.warning(f"iTunes analysis failed for '{track_name}': {e}")
        return None


async def _itunes_preview_url(track_name: str, artist_name: str, country: str) -> Optional[str]:
    query = f"{track_name} {artist_name}"
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            ITUNES_SEARCH_URL,
            params={
                "term": query,
                "media": "music",
                "entity": "song",
                "limit": 5,
                "country": country,
            },
        )
        resp.raise_for_status()

    results = resp.json().get("results", [])
    for r in results:
        url = r.get("previewUrl")
        if url:
            return url
    return None


async def _analyze_from_url(url: str) -> Optional[dict]:
    tmp_path = None
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()

        suffix = ".m4a" if "m4a" in url or "aac" in url else ".mp3"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(resp.content)
            tmp_path = f.name

        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _extract_features, tmp_path)

    except Exception as e:
        logger.warning(f"Preview URL analysis failed: {e}")
        return None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def _extract_features(path: str) -> dict:
    import librosa
    import numpy as np

    y, sr = librosa.load(path, sr=22050, duration=30.0, mono=True)

    tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
    tempo_val = float(tempo)

    rms = librosa.feature.rms(y=y)[0]
    energy = float(np.clip(np.mean(rms) / 0.1, 0, 1))
    loudness = float(librosa.amplitude_to_db(np.array([np.mean(rms)]))[0])

    flatness = float(np.mean(librosa.feature.spectral_flatness(y=y)))
    zcr = float(np.mean(librosa.feature.zero_crossing_rate(y)))

    acousticness = float(np.clip(1.0 - flatness * 200, 0, 1))
    speechiness = float(np.clip(zcr * 15, 0, 1))

    chroma = librosa.feature.chroma_stft(y=y, sr=sr)
    chroma_mean = np.mean(chroma, axis=1)
    key = int(np.argmax(chroma_mean))

    major = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    minor = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    mode = 1 if np.corrcoef(chroma_mean, major)[0, 1] > np.corrcoef(chroma_mean, minor)[0, 1] else 0

    if len(beats) > 2:
        intervals = np.diff(librosa.frames_to_time(beats, sr=sr))
        regularity = 1.0 - float(np.clip(np.std(intervals) / (np.mean(intervals) + 1e-6), 0, 1))
        danceability = float(np.clip(regularity * 0.7 + energy * 0.3, 0, 1))
    else:
        danceability = 0.5

    tempo_norm = float(np.clip((tempo_val - 60) / 120, 0, 1))
    valence = float(np.clip(mode * 0.4 + tempo_norm * 0.3 + energy * 0.3, 0, 1))
    instrumentalness = float(np.clip(1.0 - speechiness, 0, 1))

    return {
        "tempo": round(tempo_val, 1),
        "energy": round(energy, 3),
        "valence": round(valence, 3),
        "danceability": round(danceability, 3),
        "acousticness": round(acousticness, 3),
        "instrumentalness": round(instrumentalness, 3),
        "loudness": round(loudness, 1),
        "speechiness": round(speechiness, 3),
        "liveness": None,
        "mode": mode,
        "key": key,
        "time_signature": 4,
    }
