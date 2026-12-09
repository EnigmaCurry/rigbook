"""API routes for querying RBN and HamAlert spot data."""

import json
import logging
import time
from datetime import datetime, timezone

import pycountry
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rigbook.db import GlobalCache, Setting, get_global_session, get_session, resolve_setting
from rigbook.geo_centers import approx_grid_for_country, approx_grid_for_state
from rigbook.normalize import base_callsign
from rigbook.routes.pota import get_spots as get_pota_spots
from rigbook.routes.qrz import qrz_lookup
from rigbook.routes.skcc import _ensure_cache as ensure_skcc_cache
from rigbook.routes.stations import tagged_calls
from rigbook.spots import (
    freq_to_band,
    hamalert_feed,
    rbn_feed,
    rbn_idle_stopped,
    refresh_feeds,
    spot_cache,
    spotter_grids,
)

# Build country name -> ISO code lookup (cached at import time)
_COUNTRY_NAME_TO_CODE: dict[str, str] = {}
for _c in pycountry.countries:
    _COUNTRY_NAME_TO_CODE[_c.name.lower()] = _c.alpha_2
    if hasattr(_c, "common_name"):
        _COUNTRY_NAME_TO_CODE[_c.common_name.lower()] = _c.alpha_2
    if hasattr(_c, "official_name"):
        _COUNTRY_NAME_TO_CODE[_c.official_name.lower()] = _c.alpha_2
# Common aliases QRZ uses
_COUNTRY_NAME_TO_CODE.update(
    {
        "usa": "US",
        "united states": "US",
        "russia": "RU",
        "south korea": "KR",
        "north korea": "KP",
        "taiwan": "TW",
        "england": "GB",
        "scotland": "GB",
        "wales": "GB",
    }
)

router = APIRouter(prefix="/api/spots", tags=["spots"])


async def _batch_cache_lookup(
    namespace: str, callsigns: list[str], session: AsyncSession
) -> dict[str, str]:
    """Look up cached values for a batch of callsigns. Returns {call: value}."""
    if not callsigns:
        return {}
    result = await session.execute(
        select(GlobalCache.key, GlobalCache.value).where(
            GlobalCache.namespace == namespace,
            GlobalCache.key.in_(callsigns),
            GlobalCache.expires_at > time.time(),
        )
    )
    return dict(result.all())


@router.get("/")
async def query_spots(
    source: str | None = None,
    callsign: str | None = None,
    mode: str | None = None,
    band: str | None = None,
    min_freq: float | None = None,
    max_freq: float | None = None,
    skcc: str | None = None,
    max_distance: int | None = None,
    limit: int = 200,
    session: AsyncSession = Depends(get_session),
    gdb: AsyncSession = Depends(get_global_session),
):
    return await _build_spots(
        session,
        gdb,
        source=source,
        callsign=callsign,
        mode=mode,
        band=band,
        min_freq=min_freq,
        max_freq=max_freq,
        skcc=skcc,
        max_distance=max_distance,
        limit=limit,
    )


async def _build_spots(
    session: AsyncSession,
    gdb: AsyncSession,
    *,
    source: str | None = None,
    callsign: str | None = None,
    calls: set[str] | None = None,
    mode: str | None = None,
    band: str | None = None,
    min_freq: float | None = None,
    max_freq: float | None = None,
    skcc: str | None = None,
    max_distance: int | None = None,
    limit: int = 200,
) -> dict:
    """Query the live spot cache and enrich with SKCC, distance and QRZ data."""
    bands = {b.strip().lower() for b in band.split(",") if b.strip()} if band else None
    spots = await spot_cache.query(
        source=source,
        callsign=callsign,
        calls=calls,
        mode=mode,
        bands=bands,
        min_freq=min_freq,
        max_freq=max_freq,
        limit=limit,
    )

    all_calls = list({s["callsign"].upper() for s in spots})

    # Enrich with SKCC numbers for CW spots
    cw_calls = [
        c
        for c in all_calls
        if any(s["callsign"].upper() == c and s["mode"].upper().startswith("CW") for s in spots)
    ]
    if cw_calls:
        await ensure_skcc_cache(gdb)
    skcc_map = await _batch_cache_lookup("skcc", cw_calls, gdb) if cw_calls else {}

    for s in spots:
        s["skcc"] = skcc_map.get(s["callsign"].upper())

    # Filter by SKCC if requested
    if skcc == "required":
        spots = [s for s in spots if s.get("skcc")]

    # Enrich with closest spotter distance
    my_grid = (await resolve_setting("my_grid", session)).strip()
    if my_grid:
        await spotter_grids.ensure_loaded()
        all_spotters = []
        for s in spots:
            all_spotters.extend(s.get("spotters", []))
        if all_spotters:
            await spotter_grids.ensure_spotters(all_spotters)
        for s in spots:
            call, dist, snr = spotter_grids.closest_spotter(
                my_grid, s.pop("spotter_snrs", {})
            )
            s["closest_call"] = call
            s["distance_mi"] = dist
            s["closest_snr"] = snr
            s["closest_grid"] = spotter_grids.get(call) if call else None
            # Include grids for all spotters so the frontend can draw them
            sg = {}
            for sp in s.get("spotters", []):
                g = spotter_grids.get(sp)
                if g:
                    sg[sp] = g
            s["spotter_grids"] = sg
    else:
        for s in spots:
            s.pop("spotter_snrs", None)
            s["closest_call"] = None
            s["distance_mi"] = None
            s["closest_snr"] = None
            s["closest_grid"] = None

    # Filter by max distance if requested
    if max_distance is not None:
        spots = [
            s
            for s in spots
            if s.get("distance_mi") is not None and s["distance_mi"] <= max_distance
        ]

    # Enrich with country/state from QRZ cache (after all filters to minimize lookups)
    filtered_calls = list({s["callsign"].upper() for s in spots})
    qrz_map = await _batch_cache_lookup("qrz", filtered_calls, gdb)
    for s in spots:
        qrz_json = qrz_map.get(s["callsign"].upper())
        if qrz_json:
            try:
                qrz_data = json.loads(qrz_json)
                if qrz_data.get("error") == "Callsign not found":
                    s["country"] = ""
                    s["country_code"] = ""
                    s["qrz_state"] = ""
                    s["qrz_grid"] = ""
                    s["qrz_status"] = "not_found"
                else:
                    country_name = qrz_data.get("country") or ""
                    s["country"] = country_name
                    s["country_code"] = _COUNTRY_NAME_TO_CODE.get(
                        country_name.lower(), ""
                    )
                    s["qrz_state"] = qrz_data.get("state") or ""
                    s["qrz_grid"] = qrz_data.get("grid") or ""
                    if country_name or s["qrz_state"]:
                        s["qrz_status"] = "ok"
                    else:
                        s["qrz_status"] = "no_location"
            except (json.JSONDecodeError, TypeError):
                s["country"] = ""
                s["country_code"] = ""
                s["qrz_state"] = ""
                s["qrz_grid"] = ""
        else:
            s["country"] = ""
            s["country_code"] = ""
            s["qrz_state"] = ""
            s["qrz_grid"] = ""

    # Approximate grid from state/country center when QRZ has no grid
    for s in spots:
        if not s.get("qrz_grid"):
            state = s.get("qrz_state", "")
            cc = s.get("country_code", "")
            if state and cc == "US":
                approx = approx_grid_for_state(state)
            elif cc:
                approx = approx_grid_for_country(cc)
            else:
                approx = None
            if approx:
                s["qrz_grid"] = approx
                s["qrz_grid_approx"] = True

    my_callsign = (await resolve_setting("my_callsign", session)).strip()

    return {"my_grid": my_grid, "my_callsign": my_callsign, "spots": spots}


# Server-side SKCC skimmer snapshot cache
# Spots that qualify are kept for the full TTL even if distance fluctuates
_skcc_cache: dict[str, tuple[dict, float]] = {}  # callsign -> (spot_dict, first_seen)
_SKCC_TTL = 600  # 10 minutes


@router.get("/skcc")
async def skcc_skimmer(
    band: str | None = None,
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
    gdb: AsyncSession = Depends(get_global_session),
):
    """Pre-filtered SKCC skimmer view with stable TTL.

    Once a spot qualifies, it stays in the snapshot for the full 10-minute
    TTL regardless of distance fluctuations between polls.
    """
    # Read distance setting
    result = await session.execute(
        select(Setting.value).where(Setting.key == "skcc_skimmer_distance")
    )
    dist_str = result.scalar_one_or_none()
    max_dist = int(dist_str) if dist_str and dist_str.isdigit() else 500

    # Get current qualifying spots from the live cache
    fresh = (
        await _build_spots(
            session,
            gdb,
            mode="CW",
            # don't filter by band here — filter the snapshot below
            skcc="required",
            max_distance=max_dist if max_dist > 0 else None,
            limit=200,
        )
    )["spots"]

    now = time.time()
    logger = logging.getLogger("rigbook.spots")
    logger.debug(
        "SKCC skimmer: %d fresh from query, %d in snapshot cache",
        len(fresh),
        len(_skcc_cache),
    )

    # Merge fresh spots into snapshot cache
    for s in fresh:
        call = s["callsign"]
        if call in _skcc_cache:
            # Spot already in snapshot — update data but keep first_seen
            # This refreshes distance/snr/spotter data while preserving TTL
            _skcc_cache[call] = (s, _skcc_cache[call][1])
        else:
            # New spot — add to snapshot
            _skcc_cache[call] = (s, now)

    # Expire entries past TTL (based on first_seen, not last update)
    expired = [
        k for k, (_, first_seen) in _skcc_cache.items() if now - first_seen > _SKCC_TTL
    ]
    if expired:
        logger.debug("SKCC skimmer: expiring %d entries: %s", len(expired), expired)
    for k in expired:
        del _skcc_cache[k]

    logger.debug("SKCC skimmer: returning %d from snapshot", len(_skcc_cache))

    # Build result from snapshot, applying band filter
    bands = {b.strip().lower() for b in band.split(",") if b.strip()} if band else None
    results = []
    for call, (s, _) in _skcc_cache.items():
        if bands and s.get("band") not in bands:
            continue
        results.append(s)

    results.sort(key=lambda s: s.get("received_at", 0), reverse=True)
    results = results[:limit]

    await _prefetch_locations(results, session, gdb)

    return results


async def _prefetch_locations(
    results: list[dict], session: AsyncSession, gdb: AsyncSession
) -> None:
    """Fill in country/state (and an approximate grid) for skimmer cards."""
    # Prefetch QRZ data for spots missing location
    for s in results:
        if not s.get("country") and not s.get("qrz_status"):
            data = await qrz_lookup(s["callsign"], session, gdb)
            if isinstance(data, dict):
                if data.get("error") == "Callsign not found":
                    s["qrz_status"] = "not_found"
                elif data.get("error"):
                    pass  # transient error, don't set status
                else:
                    country_name = data.get("country") or ""
                    s["country"] = country_name
                    s["country_code"] = _COUNTRY_NAME_TO_CODE.get(
                        country_name.lower(), ""
                    )
                    s["qrz_state"] = data.get("state") or ""
                    if country_name or s["qrz_state"]:
                        s["qrz_status"] = "ok"
                    else:
                        s["qrz_status"] = "no_location"

    # Approximate grid from state/country center when QRZ has no grid
    for s in results:
        if not s.get("qrz_grid"):
            state = s.get("qrz_state", "")
            cc = s.get("country_code", "")
            if state and cc == "US":
                approx = approx_grid_for_state(state)
            elif cc:
                approx = approx_grid_for_country(cc)
            else:
                approx = None
            if approx:
                s["qrz_grid"] = approx
                s["qrz_grid_approx"] = True


_MODE_NORMALIZE = {
    "USB": "SSB",
    "LSB": "SSB",
    "CW-R": "CW",
    "CWR": "CW",
    "RTTY-R": "RTTY",
}


def _norm_mode(mode: str | None) -> str:
    m = (mode or "").upper()
    return _MODE_NORMALIZE.get(m, m)


def _pota_spot_epoch(spot_time: str | None) -> float:
    """Convert a POTA spotTime (UTC ISO, usually without 'Z') to epoch seconds."""
    if not spot_time:
        return 0.0
    try:
        dt = datetime.fromisoformat(spot_time.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


@router.get("/tagged")
async def tagged_skimmer(
    tag: list[int] = Query(default=[]),
    band: str | None = None,
    pota: bool = True,
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
    gdb: AsyncSession = Depends(get_global_session),
):
    """Live spots for stations carrying any of the given tag ids.

    Merges RBN/HamAlert spots with POTA activator spots. When a station
    shows up in both on the same band, the POTA park info is attached to
    the RBN spot instead of listing it twice (matched on band and mode).

    Each spot carries the station's full ``tags`` list (for grouping into
    per-tag sections) and ``on_pota``: whether the station has *any* live
    POTA spot, so the Hunting page can leave activators to the POTA list.
    """
    pmap = await tagged_calls(tag, session)
    if not pmap:
        return []
    calls = set(pmap)
    on_pota: set[str] = set()

    results = (await _build_spots(session, gdb, calls=calls, limit=200))["spots"]
    for s in results:
        s["tags"] = pmap.get(base_callsign(s["callsign"]), [])
        s["pota"] = None
        s["on_pota"] = False

    if pota:
        by_key = {
            (base_callsign(s["callsign"]), s.get("band"), _norm_mode(s.get("mode"))): s
            for s in results
        }
        for p in await get_pota_spots():
            call = (p.get("activator") or "").upper()
            base = base_callsign(call)
            if base not in calls:
                continue
            on_pota.add(base)
            try:
                freq = float(p.get("frequency") or 0)
            except (TypeError, ValueError):
                freq = 0.0
            p_band = freq_to_band(freq)
            park = {
                "reference": p.get("reference") or "",
                "name": p.get("name") or "",
                "locationDesc": p.get("locationDesc") or "",
                "grid4": p.get("grid4") or "",
            }
            p_mode = (p.get("mode") or "").upper()
            key = (base, p_band, _norm_mode(p_mode))
            existing = by_key.get(key)
            if existing is not None:
                existing["pota"] = park
                continue
            entry = {
                "callsign": call,
                "frequency": round(freq, 1),
                "mode": p_mode,
                "band": p_band,
                "source": "POTA",
                "received_at": _pota_spot_epoch(p.get("spotTime")),
                "comment": p.get("comments") or "",
                "spotter_count": 0,
                "distance_mi": None,
                "closest_snr": None,
                "skcc": None,
                "tags": pmap.get(base, []),
                "pota": park,
                "country": "",
                "qrz_state": "",
            }
            by_key[key] = entry
            results.append(entry)

    for s in results:
        s["on_pota"] = base_callsign(s["callsign"]) in on_pota

    bands = {b.strip().lower() for b in band.split(",") if b.strip()} if band else None
    if bands:
        results = [s for s in results if s.get("band") in bands]

    results.sort(key=lambda s: s.get("received_at") or 0, reverse=True)
    results = results[:limit]
    await _prefetch_locations(results, session, gdb)
    return results


@router.get("/status")
async def feed_status(session: AsyncSession = Depends(get_session)):
    result = await session.execute(
        select(Setting).where(Setting.key.in_(["rbn_enabled", "hamalert_enabled"]))
    )
    settings = {s.key: s.value for s in result.scalars().all()}
    rbn_enabled = settings.get("rbn_enabled", "false").lower() == "true"
    ha_enabled = settings.get("hamalert_enabled", "false").lower() == "true"

    cache_stats = await spot_cache.stats()

    return {
        "rbn": {
            "connected": rbn_feed.connected,
            "enabled": rbn_enabled,
            "idle_stopped": rbn_idle_stopped(),
        },
        "hamalert": {
            "connected": hamalert_feed.connected,
            "enabled": ha_enabled,
        },
        **cache_stats,
    }


@router.get("/modes")
async def list_modes():
    return await spot_cache.modes()


@router.get("/bands")
async def band_summary():
    return await spot_cache.band_summary()


@router.post("/restart")
async def restart_feeds():
    await refresh_feeds()
    return {"ok": True}
