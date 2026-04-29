"""OneMap helper.

  - Issues a fresh JWT using ONEMAP_EMAIL/PASSWORD and caches it
    in Redis until ~5 minutes before expiry.
  - Falls back to the static ONEMAP_TOKEN env value if creds are
    missing, so the dev experience still works on day 1.

Auth endpoint:  POST https://www.onemap.gov.sg/api/auth/post/getToken
Themes search:  GET  https://www.onemap.gov.sg/api/public/themesvc/retrieveTheme

Note: OneMap migrated paths a couple of times. We centralise URLs
here so swapping is a one-line change.
"""
from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx
import redis.asyncio as aioredis
import structlog

from .config import settings

log = structlog.get_logger(__name__)

_AUTH_URL = "https://www.onemap.gov.sg/api/auth/post/getToken"
_THEME_URL = "https://www.onemap.gov.sg/api/public/themesvc/retrieveTheme"

_REDIS_KEY = "onemap:token"


def _decode_exp(jwt: str) -> int | None:
    """Read `exp` from a JWT without verifying signature."""
    try:
        payload_b64 = jwt.split(".")[1]
        # base64 padding
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        return int(payload.get("exp", 0)) or None
    except Exception:  # noqa: BLE001
        return None


class OneMapClient:
    def __init__(self, redis: aioredis.Redis) -> None:
        self._redis = redis
        self._http = httpx.AsyncClient(timeout=15.0)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get_token(self) -> str | None:
        # 1. Check Redis cache.
        cached = await self._redis.get(_REDIS_KEY)
        if cached:
            exp = _decode_exp(cached)
            if exp and exp - 300 > time.time():
                return cached

        # 2. Try fresh login.
        if settings.onemap_email and settings.onemap_password:
            try:
                r = await self._http.post(
                    _AUTH_URL,
                    json={
                        "email": settings.onemap_email,
                        "password": settings.onemap_password,
                    },
                )
                r.raise_for_status()
                token = r.json().get("access_token")
                if token:
                    exp = _decode_exp(token) or int(time.time()) + 60 * 60
                    ttl = max(60, exp - int(time.time()) - 300)
                    await self._redis.set(_REDIS_KEY, token, ex=ttl)
                    log.info("onemap_token_refreshed", ttl=ttl)
                    return token
            except httpx.HTTPError as e:
                log.warning("onemap_login_failed", err=str(e))

        # 3. Fall back to the static token from env.
        if settings.onemap_token:
            log.info("onemap_using_static_token")
            return settings.onemap_token

        log.error("onemap_no_token_available")
        return None

    async def retrieve_theme(self, query_name: str) -> dict[str, Any] | None:
        token = await self.get_token()
        if not token:
            return None
        try:
            r = await self._http.get(
                _THEME_URL,
                params={"queryName": query_name},
                headers={"Authorization": token},
            )
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as e:
            log.warning("onemap_theme_failed", query=query_name, err=str(e))
            return None
