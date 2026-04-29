"""One-shot importer: OneMap Themes → `parks` table.

Run from the ingest container:

    docker compose exec ingest python -m worker.import_parks

Re-running is safe — we delete all rows we previously inserted from a
given source before re-inserting. Use --themes to override the default
list, --token to override the env token.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

import httpx
import structlog

from .config import settings
from .logging_config import configure_logging
from .writer import _to_psycopg_dsn

import psycopg

configure_logging()
log = structlog.get_logger(__name__)

# (queryName, our category label)
DEFAULT_THEMES: list[tuple[str, str]] = [
    ("nationalparks", "park"),
    ("sportsg_sport_facilities", "sports_facility"),
]

THEME_URL = "https://www.onemap.gov.sg/api/public/themesvc/retrieveTheme"


async def fetch_theme(client: httpx.AsyncClient, token: str, query_name: str) -> list[dict[str, Any]]:
    """Return only the *result* rows (drop the metadata header at index 0)."""
    r = await client.get(
        THEME_URL,
        params={"queryName": query_name},
        headers={"Authorization": token},
        timeout=30.0,
    )
    r.raise_for_status()
    payload = r.json()
    if "error" in payload:
        log.warning("theme_error", query=query_name, error=payload["error"])
        return []
    rows = payload.get("SrchResults") or []
    if not rows:
        return []
    # rows[0] is metadata: {"FeatCount":..., "Theme_Name":..., ...}
    if "FeatCount" in rows[0] or "Theme_Name" in rows[0]:
        rows = rows[1:]
    return rows


def parse_latlng(s: str) -> tuple[float, float] | None:
    """OneMap returns "lat,lng" as a single comma-separated string."""
    try:
        parts = [p.strip() for p in s.split(",")]
        if len(parts) != 2:
            return None
        return float(parts[0]), float(parts[1])
    except (TypeError, ValueError):
        return None


def upsert_parks(dsn: str, source: str, category: str, rows: list[dict[str, Any]]) -> int:
    """Replace all parks with `source = ?` then bulk-insert the new ones."""
    valid: list[tuple[str, str, float, float, str, str]] = []
    skipped = 0
    for r in rows:
        name = (r.get("NAME") or "").strip()
        ll = parse_latlng(r.get("LatLng") or "")
        if not name or not ll:
            skipped += 1
            continue
        lat, lon = ll
        # Quick sanity check on Singapore bbox
        if not (1.15 < lat < 1.50 and 103.55 < lon < 104.10):
            skipped += 1
            continue
        valid.append((name, category, lon, lat, source, json.dumps(r)))

    if not valid:
        log.warning("nothing_to_insert", source=source, skipped=skipped)
        return 0

    with psycopg.connect(_to_psycopg_dsn(dsn), autocommit=False) as c, c.cursor() as cur:
        cur.execute("DELETE FROM parks WHERE source = %s;", (source,))
        cur.executemany(
            """
            INSERT INTO parks (name, category, geom, centroid, source, raw_attributes)
            VALUES (
              %s, %s,
              ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
              ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
              %s, %s::jsonb
            );
            """,
            [
                (name, category, lon, lat, lon, lat, source, raw)
                for (name, category, lon, lat, source, raw) in valid
            ],
        )
        c.commit()
    log.info("parks_imported", source=source, inserted=len(valid), skipped=skipped)
    return len(valid)


async def amain() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--themes",
        nargs="+",
        default=None,
        help="Pairs of theme:category (e.g. 'nationalparks:park playground:playground'). "
             "Defaults to nationalparks + sportsg_sport_facilities.",
    )
    parser.add_argument("--token", default=None, help="Override OneMap token")
    args = parser.parse_args()

    themes: list[tuple[str, str]]
    if args.themes:
        themes = []
        for spec in args.themes:
            if ":" not in spec:
                log.error("bad_theme_spec", spec=spec)
                sys.exit(2)
            name, cat = spec.split(":", 1)
            themes.append((name, cat))
    else:
        themes = DEFAULT_THEMES

    token = args.token or settings.onemap_token
    if not token:
        log.error("no_token", hint="set ONEMAP_TOKEN in .env or pass --token")
        sys.exit(2)

    total = 0
    async with httpx.AsyncClient() as client:
        for query_name, category in themes:
            try:
                rows = await fetch_theme(client, token, query_name)
            except httpx.HTTPError as e:
                log.error("theme_fetch_failed", query=query_name, err=str(e))
                continue
            if not rows:
                log.warning("theme_empty", query=query_name)
                continue
            inserted = upsert_parks(
                settings.sync_database_url,
                source=f"onemap_theme:{query_name}",
                category=category,
                rows=rows,
            )
            total += inserted

    log.info("import_done", total=total)


def main() -> None:
    asyncio.run(amain())


if __name__ == "__main__":
    main()
