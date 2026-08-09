from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import DailySummary, HealthSnapshot, OAuthToken

logger = logging.getLogger(__name__)

WHOOP_AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
WHOOP_TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
WHOOP_API_BASE = "https://api.prod.whoop.com/developer/v2"
WHOOP_API_V1 = "https://api.prod.whoop.com/developer/v1"  # heart rate endpoint only
WHOOP_SCOPES = (
    "offline read:recovery read:cycles read:workout read:sleep read:profile read:body_measurement"
)


def get_auth_url(state: str) -> str:
    params = {
        "client_id": settings.whoop_client_id,
        "response_type": "code",
        "redirect_uri": settings.whoop_redirect_uri,
        "scope": WHOOP_SCOPES,
        "state": state,
    }
    return f"{WHOOP_AUTH_URL}?{urlencode(params)}"


async def exchange_code(code: str, db: AsyncSession) -> OAuthToken:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            WHOOP_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.whoop_redirect_uri,
                "client_id": settings.whoop_client_id,
                "client_secret": settings.whoop_client_secret,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    result = await db.execute(select(OAuthToken).where(OAuthToken.service == "whoop"))
    token = result.scalar_one_or_none()

    if token:
        token.access_token = data["access_token"]
        token.refresh_token = data.get("refresh_token", token.refresh_token)
        token.expires_at = datetime.utcnow() + timedelta(seconds=data.get("expires_in", 3600))
        token.scope = data.get("scope")
        token.updated_at = datetime.utcnow()
    else:
        token = OAuthToken(
            service="whoop",
            access_token=data["access_token"],
            refresh_token=data.get("refresh_token", ""),
            expires_at=datetime.utcnow() + timedelta(seconds=data.get("expires_in", 3600)),
            scope=data.get("scope"),
        )
        db.add(token)

    await db.commit()
    return token


async def get_valid_token(db: AsyncSession) -> Optional[str]:
    result = await db.execute(select(OAuthToken).where(OAuthToken.service == "whoop"))
    token = result.scalar_one_or_none()
    if not token:
        return None
    if datetime.utcnow() >= token.expires_at - timedelta(seconds=60):
        token = await _refresh_token(token, db)
    return token.access_token


async def _refresh_token(token: OAuthToken, db: AsyncSession) -> OAuthToken:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            WHOOP_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": token.refresh_token,
                "client_id": settings.whoop_client_id,
                "client_secret": settings.whoop_client_secret,
            },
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


async def sync_heart_rate(db: AsyncSession, minutes_back: int = 6) -> None:
    access_token = await get_valid_token(db)
    if not access_token:
        return

    end = datetime.utcnow()
    start = end - timedelta(minutes=minutes_back)

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{WHOOP_API_V1}/metrics/heart_rate",
            headers={"Authorization": f"Bearer {access_token}"},
            params={
                "start": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "end": end.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "step": 6,  # minimum resolution Whoop supports (seconds)
                "order": "ASC",
            },
        )

    if resp.status_code == 404:
        return
    resp.raise_for_status()

    inserted = 0
    for entry in resp.json().get("values", []):
        ts = datetime.fromisoformat(entry["time"].replace("Z", "+00:00")).replace(tzinfo=None)

        result = await db.execute(
            select(HealthSnapshot).where(HealthSnapshot.timestamp == ts)
        )
        if not result.scalar_one_or_none():
            db.add(HealthSnapshot(timestamp=ts, heart_rate=entry.get("data"), source="whoop"))
            inserted += 1

    if inserted:
        await db.commit()
        logger.debug(f"Whoop HR: inserted {inserted} snapshots")


async def sync_daily_data(db: AsyncSession, full: bool = True) -> None:
    """
    full=True:  paginate entire available history (initial connect / nightly job).
    full=False: fetch only the newest page — refreshes today's recovery,
                strain-so-far, and last night's sleep. Used on demand when
                recommendations are requested, so they reflect current state.
    """
    access_token = await get_valid_token(db)
    if not access_token:
        return

    max_pages = None if full else 1
    await _sync_recovery(access_token, db, max_pages)
    await _sync_cycles(access_token, db, max_pages)
    await _sync_sleep(access_token, db, max_pages)


async def _whoop_fetch_all(
    access_token: str, endpoint: str, max_pages: Optional[int] = None
) -> list[dict]:
    """Paginate a Whoop v2 endpoint (newest first), up to max_pages if given."""
    records: list[dict] = []
    params: dict = {"limit": 25}
    pages = 0

    async with httpx.AsyncClient() as client:
        while True:
            resp = await client.get(
                endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
            )
            resp.raise_for_status()
            body = resp.json()
            page = body.get("records", [])
            records.extend(page)
            pages += 1
            next_token = body.get("next_token")
            if not next_token or (max_pages is not None and pages >= max_pages):
                break
            params = {"limit": 25, "nextToken": next_token}

    return records


async def _sync_recovery(
    access_token: str, db: AsyncSession, max_pages: Optional[int] = None
) -> None:
    """Recovery score, resting HR, HRV — all live on the /recovery endpoint."""
    records = await _whoop_fetch_all(access_token, f"{WHOOP_API_BASE}/recovery", max_pages)
    logger.info(f"Whoop recovery: {len(records)} records fetched")

    for record in records:
        score = record.get("score") or {}
        created = record.get("created_at", "")[:10]
        if not created:
            continue

        record_date = datetime.strptime(created, "%Y-%m-%d").date()
        result = await db.execute(
            select(DailySummary).where(DailySummary.date == record_date)
        )
        summary = result.scalar_one_or_none() or DailySummary(date=record_date)

        summary.recovery_score = score.get("recovery_score")
        summary.rhr = score.get("resting_heart_rate")
        summary.hrv_avg = score.get("hrv_rmssd_milli")
        summary.spo2 = score.get("spo2_percentage")

        if not summary.id:
            db.add(summary)

    await db.commit()


async def _sync_cycles(
    access_token: str, db: AsyncSession, max_pages: Optional[int] = None
) -> None:
    """Strain score lives on the /cycle endpoint."""
    records = await _whoop_fetch_all(access_token, f"{WHOOP_API_BASE}/cycle", max_pages)
    logger.info(f"Whoop cycles: {len(records)} records fetched")

    for cycle in records:
        score = cycle.get("score") or {}
        start = cycle.get("start", "")[:10]
        if not start:
            continue

        cycle_date = datetime.strptime(start, "%Y-%m-%d").date()
        result = await db.execute(
            select(DailySummary).where(DailySummary.date == cycle_date)
        )
        summary = result.scalar_one_or_none() or DailySummary(date=cycle_date)
        summary.strain_score = score.get("strain")

        if not summary.id:
            db.add(summary)

    await db.commit()


async def _sync_sleep(
    access_token: str, db: AsyncSession, max_pages: Optional[int] = None
) -> None:
    records = await _whoop_fetch_all(access_token, f"{WHOOP_API_BASE}/activity/sleep", max_pages)
    logger.info(f"Whoop sleep: {len(records)} records fetched")

    for sleep in records:
        # Skip naps — only process primary sleep
        if sleep.get("nap"):
            continue

        score = sleep.get("score") or {}
        stages = score.get("stage_summary") or {}
        start_str = sleep.get("start", "")[:10]
        if not start_str:
            continue

        sleep_date = datetime.strptime(start_str, "%Y-%m-%d").date()
        result = await db.execute(
            select(DailySummary).where(DailySummary.date == sleep_date)
        )
        summary = result.scalar_one_or_none() or DailySummary(date=sleep_date)

        summary.sleep_score = score.get("sleep_performance_percentage")
        summary.sleep_efficiency = score.get("sleep_efficiency_percentage")
        summary.deep_sleep_ms = stages.get("total_slow_wave_sleep_time_milli")
        summary.rem_sleep_ms = stages.get("total_rem_sleep_time_milli")
        summary.light_sleep_ms = stages.get("total_light_sleep_time_milli")

        if sleep.get("start") and sleep.get("end"):
            start_ts = datetime.fromisoformat(sleep["start"].replace("Z", "+00:00"))
            end_ts = datetime.fromisoformat(sleep["end"].replace("Z", "+00:00"))
            summary.sleep_duration_ms = int((end_ts - start_ts).total_seconds() * 1000)

        if not summary.id:
            db.add(summary)

    await db.commit()
