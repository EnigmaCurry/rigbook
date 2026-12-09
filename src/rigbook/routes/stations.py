"""Per-callsign station records: tags and notes.

A Station is one row per operator (base callsign), as opposed to Contact
which is one row per QSO. Tags are attached to stations; on the Hunting
page each tag can be turned on as its own section of live spots.
"""

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rigbook.db import (
    Contact,
    Station,
    StationTag,
    Tag,
    get_global_session,
    get_session,
)
from rigbook.normalize import base_callsign, parse_callsign_list
from rigbook.routes.contacts import ContactResponse

stations_router = APIRouter(prefix="/api/stations", tags=["stations"])
tags_router = APIRouter(prefix="/api/tags", tags=["tags"])


# --- Helpers ---------------------------------------------------------------


def _clean_tag_name(name: str) -> str:
    cleaned = " ".join((name or "").split())
    if not cleaned:
        raise HTTPException(status_code=400, detail="Tag name is required")
    if len(cleaned) > 40:
        raise HTTPException(status_code=400, detail="Tag name is too long (max 40)")
    if "/" in cleaned:
        raise HTTPException(status_code=400, detail="Tag name cannot contain '/'")
    return cleaned


_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _clean_color(color: str | None) -> str | None:
    """Validate a "#rrggbb" color. Empty string clears the override."""
    if color is None or not color.strip():
        return None
    color = color.strip()
    if not _HEX_COLOR.match(color):
        raise HTTPException(status_code=400, detail="Color must be #rrggbb")
    return color.lower()


def _require_call(call: str) -> str:
    base = base_callsign(call)
    if not base:
        raise HTTPException(status_code=400, detail="Callsign is required")
    return base


def _tag_dict(tag: Tag, count: int | None = None) -> dict:
    d = {
        "id": tag.id,
        "name": tag.name,
        "description": tag.description or "",
        "color": tag.color,
    }
    if count is not None:
        d["count"] = count
    return d


async def _get_tag_by_name(name: str, session: AsyncSession) -> Tag | None:
    # Tag.name uses NOCASE collation, so this match is case-insensitive.
    return (
        await session.execute(select(Tag).where(Tag.name == name))
    ).scalar_one_or_none()


async def _get_station(call: str, session: AsyncSession) -> Station | None:
    return (
        await session.execute(select(Station).where(Station.call == call))
    ).scalar_one_or_none()


async def _station_tags(station_id: int, session: AsyncSession) -> list[Tag]:
    rows = await session.execute(
        select(Tag)
        .join(StationTag, StationTag.tag_id == Tag.id)
        .where(StationTag.station_id == station_id)
        .order_by(Tag.name)
    )
    return list(rows.scalars().all())


async def _station_dict(call: str, session: AsyncSession) -> dict:
    station = await _get_station(call, session)
    if not station:
        return {"call": call, "exists": False, "notes": "", "tags": []}
    tags = await _station_tags(station.id, session)
    return {
        "call": station.call,
        "exists": True,
        "notes": station.notes or "",
        "tags": [_tag_dict(t) for t in tags],
    }


async def _prune_station_if_empty(station: Station, session: AsyncSession) -> None:
    """Delete a station row once it has neither tags nor notes."""
    if station.notes:
        return
    has_tags = (
        await session.execute(
            select(StationTag.id).where(StationTag.station_id == station.id).limit(1)
        )
    ).scalar_one_or_none()
    if has_tags is None:
        await session.delete(station)


async def tagged_calls(
    tag_ids: list[int], session: AsyncSession
) -> dict[str, list[dict]]:
    """Stations carrying any of ``tag_ids``, with *all* of their tags.

    Returns {base_call: [tag dict, ...]}. All tags are included (not just
    the requested ones) so a spot card can show the station's full set.
    """
    if not tag_ids:
        return {}
    wanted = select(StationTag.station_id).where(StationTag.tag_id.in_(tag_ids))
    rows = await session.execute(
        select(Station.call, Tag)
        .join(StationTag, StationTag.station_id == Station.id)
        .join(Tag, Tag.id == StationTag.tag_id)
        .where(Station.id.in_(wanted))
        .order_by(Station.call, Tag.name)
    )
    result: dict[str, list[dict]] = {}
    for call, tag in rows.all():
        result.setdefault(call, []).append(_tag_dict(tag))
    return result


# --- Stations --------------------------------------------------------------


@stations_router.get("")
async def list_stations(
    tag: list[str] = Query(default=[]),
    match: str = "any",
    session: AsyncSession = Depends(get_session),
):
    """List stations, optionally filtered by tag name(s).

    ``?tag=LICW&tag=CWOPS`` returns stations with any of those tags;
    add ``&match=all`` to require every listed tag.
    """
    if match not in ("any", "all"):
        raise HTTPException(status_code=400, detail="match must be 'any' or 'all'")

    query = select(Station).order_by(Station.call)
    if tag:
        names = [_clean_tag_name(t) for t in tag]
        tag_rows = (
            await session.execute(select(Tag.id).where(Tag.name.in_(names)))
        ).all()
        tag_ids = [r[0] for r in tag_rows]
        if match == "all" and len(tag_ids) < len(set(n.lower() for n in names)):
            return []  # at least one requested tag doesn't exist
        if not tag_ids:
            return []
        matching = (
            select(StationTag.station_id)
            .where(StationTag.tag_id.in_(tag_ids))
            .group_by(StationTag.station_id)
        )
        if match == "all":
            matching = matching.having(
                func.count(func.distinct(StationTag.tag_id)) == len(tag_ids)
            )
        query = query.where(Station.id.in_(matching))

    stations = (await session.execute(query)).scalars().all()

    # Fetch all tags for the returned stations in one query
    tags_by_station: dict[int, list[dict]] = {s.id: [] for s in stations}
    if stations:
        rows = await session.execute(
            select(StationTag.station_id, Tag)
            .join(Tag, Tag.id == StationTag.tag_id)
            .where(StationTag.station_id.in_(tags_by_station.keys()))
            .order_by(Tag.name)
        )
        for station_id, t in rows.all():
            tags_by_station[station_id].append(_tag_dict(t))

    return [
        {"call": s.call, "notes": s.notes or "", "tags": tags_by_station[s.id]}
        for s in stations
    ]


@stations_router.get("/{call:path}/tags")
async def get_station_tags(call: str, session: AsyncSession = Depends(get_session)):
    return (await _station_dict(_require_call(call), session))["tags"]


async def qrz_alias_calls(
    base: str, session: AsyncSession, gdb: AsyncSession
) -> set[str]:
    """Other base callsigns QRZ ties to this station (best-effort).

    Includes the record's own callsign (looking up an old call can return
    the operator's current record) and its ``aliases`` list. Returns an
    empty set when QRZ isn't configured, the call isn't found, or the
    lookup fails.
    """
    from rigbook.routes.qrz import qrz_lookup

    try:
        data = await qrz_lookup(base, session, gdb)
    except Exception:
        return set()
    if not isinstance(data, dict) or data.get("error"):
        return set()
    calls = {base_callsign(data.get("call"))}
    for alias in (data.get("aliases") or "").split(","):
        calls.add(base_callsign(alias))
    calls.discard("")
    calls.discard(base)
    return calls


@stations_router.get("/{call:path}/contacts", response_model=list[ContactResponse])
async def get_station_contacts(
    call: str,
    aliases: bool = True,
    session: AsyncSession = Depends(get_session),
    gdb: AsyncSession = Depends(get_global_session),
):
    """All QSOs with this station, newest first.

    Matches on base callsign, so W1ABC/P and VE3/W1ABC count as W1ABC.
    With ``aliases`` (default), QSOs logged under the station's other
    callsigns on QRZ (previous calls, current call) are included too.
    """
    base = _require_call(call)
    group = {base}
    if aliases:
        group |= await qrz_alias_calls(base, session, gdb)
    # Narrow in SQL with substring matches, then confirm the base call in Python
    rows = await session.execute(
        select(Contact)
        .where(or_(*(Contact.call.ilike(f"%{c}%") for c in sorted(group))))
        .order_by(Contact.timestamp.desc())
    )
    return [c for c in rows.scalars().all() if base_callsign(c.call) in group]


class StationTagAdd(BaseModel):
    name: str
    create: bool = False


@stations_router.post("/{call:path}/tags")
async def add_station_tag(
    call: str, body: StationTagAdd, session: AsyncSession = Depends(get_session)
):
    """Attach a tag to a station.

    If the tag doesn't exist yet, it's created when ``create`` is true;
    otherwise this returns 404.
    """
    base = _require_call(call)
    name = _clean_tag_name(body.name)

    tag = await _get_tag_by_name(name, session)
    if not tag:
        if not body.create:
            raise HTTPException(status_code=404, detail=f"Tag '{name}' not found")
        tag = Tag(name=name)
        session.add(tag)
        await session.flush()

    station = await _get_station(base, session)
    now = datetime.now(timezone.utc)
    if not station:
        station = Station(call=base, created_at=now)
        session.add(station)
        await session.flush()

    exists = (
        await session.execute(
            select(StationTag.id).where(
                StationTag.station_id == station.id, StationTag.tag_id == tag.id
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        session.add(StationTag(station_id=station.id, tag_id=tag.id))
        station.updated_at = now

    await session.commit()
    return await _station_dict(base, session)


@stations_router.delete("/{call:path}/tags/{tag_name}")
async def remove_station_tag(
    call: str, tag_name: str, session: AsyncSession = Depends(get_session)
):
    base = _require_call(call)
    station = await _get_station(base, session)
    tag = await _get_tag_by_name(_clean_tag_name(tag_name), session)
    if station and tag:
        await session.execute(
            delete(StationTag).where(
                StationTag.station_id == station.id, StationTag.tag_id == tag.id
            )
        )
        station.updated_at = datetime.now(timezone.utc)
        await _prune_station_if_empty(station, session)
        await session.commit()
    return await _station_dict(base, session)


@stations_router.get("/{call:path}")
async def get_station(call: str, session: AsyncSession = Depends(get_session)):
    return await _station_dict(_require_call(call), session)


class StationUpdate(BaseModel):
    notes: str | None = None


@stations_router.put("/{call:path}")
async def update_station(
    call: str, body: StationUpdate, session: AsyncSession = Depends(get_session)
):
    base = _require_call(call)
    station = await _get_station(base, session)
    notes = (body.notes or "").strip() or None
    now = datetime.now(timezone.utc)
    if not station:
        if notes is None:
            return await _station_dict(base, session)
        station = Station(call=base, created_at=now)
        session.add(station)
    station.notes = notes
    station.updated_at = now
    await session.flush()
    await _prune_station_if_empty(station, session)
    await session.commit()
    return await _station_dict(base, session)


# --- Tags ------------------------------------------------------------------


@tags_router.get("")
async def list_tags(session: AsyncSession = Depends(get_session)):
    """All tags with the number of stations carrying each."""
    counts = (
        select(StationTag.tag_id, func.count().label("n"))
        .group_by(StationTag.tag_id)
        .subquery()
    )
    rows = await session.execute(
        select(Tag, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.tag_id == Tag.id)
        .order_by(Tag.name)
    )
    return [_tag_dict(t, n) for t, n in rows.all()]


class TagCreate(BaseModel):
    name: str
    description: str | None = None
    color: str | None = None


@tags_router.post("")
async def create_tag(body: TagCreate, session: AsyncSession = Depends(get_session)):
    name = _clean_tag_name(body.name)
    if await _get_tag_by_name(name, session):
        raise HTTPException(status_code=409, detail=f"Tag '{name}' already exists")
    tag = Tag(
        name=name,
        description=(body.description or "").strip() or None,
        color=_clean_color(body.color),
    )
    session.add(tag)
    await session.commit()
    return _tag_dict(tag, 0)


class TagUpdate(BaseModel):
    """Fields left out are unchanged; send ``color: ""`` to clear an override."""

    name: str | None = None
    description: str | None = None
    color: str | None = None


@tags_router.patch("/{tag_id}")
async def update_tag(
    tag_id: int, body: TagUpdate, session: AsyncSession = Depends(get_session)
):
    tag = await session.get(Tag, tag_id)
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    if body.name is not None:
        name = _clean_tag_name(body.name)
        other = await _get_tag_by_name(name, session)
        if other and other.id != tag.id:
            raise HTTPException(status_code=409, detail=f"Tag '{name}' already exists")
        tag.name = name
    if body.description is not None:
        tag.description = body.description.strip() or None
    if body.color is not None:
        tag.color = _clean_color(body.color)
    await session.commit()
    count = (
        await session.execute(select(func.count()).where(StationTag.tag_id == tag.id))
    ).scalar() or 0
    return _tag_dict(tag, count)


@tags_router.delete("/{tag_id}")
async def delete_tag(tag_id: int, session: AsyncSession = Depends(get_session)):
    tag = await session.get(Tag, tag_id)
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    station_ids = [
        r[0]
        for r in (
            await session.execute(
                select(StationTag.station_id).where(StationTag.tag_id == tag_id)
            )
        ).all()
    ]
    await session.execute(delete(StationTag).where(StationTag.tag_id == tag_id))
    await session.delete(tag)
    await session.flush()
    for sid in station_ids:
        station = await session.get(Station, sid)
        if station:
            await _prune_station_if_empty(station, session)
    await session.commit()
    return {"ok": True}


# --- Bulk tagging ------------------------------------------------------------

_CHUNK = 500  # stay well under SQLite's bound-parameter limit


def _chunks(items: list, size: int = _CHUNK):
    for i in range(0, len(items), size):
        yield items[i : i + size]


class BulkTag(BaseModel):
    calls: str  # free-form text: one or many callsigns, any separators
    tags: list[str]
    remove_from_others: bool = False
    dry_run: bool = True


@tags_router.post("/bulk")
async def bulk_tag(body: BulkTag, session: AsyncSession = Depends(get_session)):
    """Tag every callsign in a list with one or more tags.

    Missing tags and stations are created. With ``remove_from_others``, each
    tag is also removed from every station that is *not* in the list.
    ``dry_run`` (the default) reports what would change without changing
    anything; the real run uses the same code path, in one transaction.
    """
    calls, ignored = parse_callsign_list(body.calls)
    if not calls:
        raise HTTPException(status_code=400, detail="No callsigns recognized")
    names: list[str] = []
    for n in body.tags:
        name = _clean_tag_name(n)
        if name.lower() not in {x.lower() for x in names}:
            names.append(name)
    if not names:
        raise HTTPException(status_code=400, detail="Choose at least one tag")

    callset = set(calls)
    stations: dict[str, Station] = {}
    for chunk in _chunks(calls):
        rows = await session.execute(select(Station).where(Station.call.in_(chunk)))
        for s in rows.scalars().all():
            stations[s.call] = s
    new_station_calls = sorted(callset - set(stations))

    results = []
    touched_station_ids: set[int] = set()
    for name in names:
        tag = await _get_tag_by_name(name, session)
        tagged: dict[str, int] = {}  # call -> station id, stations carrying this tag
        if tag:
            rows = await session.execute(
                select(Station.call, Station.id)
                .join(StationTag, StationTag.station_id == Station.id)
                .where(StationTag.tag_id == tag.id)
            )
            tagged = dict(rows.all())
        to_add = [c for c in calls if c not in tagged]
        already = len(callset) - len(to_add)
        to_remove = sorted(set(tagged) - callset) if body.remove_from_others else []
        results.append(
            {
                "name": tag.name if tag else name,
                "exists": tag is not None,
                "add": len(to_add),
                "already": already,
                "remove": len(to_remove),
                "remove_calls": to_remove,
            }
        )
        if body.dry_run:
            continue

        if not tag:
            tag = Tag(name=name)
            session.add(tag)
            await session.flush()
        now = datetime.now(timezone.utc)
        for c in to_add:
            station = stations.get(c)
            if station is None:
                station = Station(call=c, created_at=now)
                session.add(station)
                await session.flush()
                stations[c] = station
            station.updated_at = now
            session.add(StationTag(station_id=station.id, tag_id=tag.id))
        if to_remove:
            ids = [tagged[c] for c in to_remove]
            for chunk in _chunks(ids):
                await session.execute(
                    delete(StationTag).where(
                        StationTag.tag_id == tag.id, StationTag.station_id.in_(chunk)
                    )
                )
            touched_station_ids.update(ids)

    if not body.dry_run:
        await session.flush()
        # Stations that lost their last tag and have no notes go away
        for chunk in _chunks(sorted(touched_station_ids)):
            rows = await session.execute(
                select(Station).where(
                    Station.id.in_(chunk),
                    ~Station.id.in_(select(StationTag.station_id)),
                )
            )
            for station in rows.scalars().all():
                if not station.notes:
                    await session.delete(station)
        await session.commit()

    return {
        "dry_run": body.dry_run,
        "recognized": len(calls),
        "calls": calls,
        "ignored": ignored,
        "new_stations": len(new_station_calls),
        "tags": results,
    }
