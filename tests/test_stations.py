"""Tests for station records, tags, and the tagged Hunting skimmer."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from rigbook.db import Base, get_global_session, get_session
from rigbook.normalize import base_callsign
from rigbook.routes import spots as spots_routes
from rigbook.routes.contacts import router as contacts_router
from rigbook.routes.stations import stations_router, tags_router


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "test.db"
    sync_engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(sync_engine)
    sync_engine.dispose()

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_session():
        async with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(stations_router)
    app.include_router(tags_router)
    app.include_router(spots_routes.router)
    app.include_router(contacts_router)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_global_session] = override_session
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# base_callsign
# ---------------------------------------------------------------------------


class TestBaseCallsign:
    def test_plain(self):
        assert base_callsign("wa7pge") == "WA7PGE"

    def test_portable_suffix(self):
        assert base_callsign("WA7PGE/P") == "WA7PGE"
        assert base_callsign("WA7PGE/7") == "WA7PGE"
        assert base_callsign("WA7PGE/QRP") == "WA7PGE"

    def test_dx_prefix(self):
        assert base_callsign("VE3/WA7PGE") == "WA7PGE"

    def test_prefix_and_suffix(self):
        assert base_callsign("VE3/WA7PGE/P") == "WA7PGE"

    def test_empty(self):
        assert base_callsign("") == ""
        assert base_callsign(None) == ""
        assert base_callsign(" / ") == ""


# ---------------------------------------------------------------------------
# Tags and station records
# ---------------------------------------------------------------------------


def test_unknown_station_is_empty(client):
    r = client.get("/api/stations/WA7PGE")
    assert r.status_code == 200
    assert r.json() == {"call": "WA7PGE", "exists": False, "notes": "", "tags": []}


def test_tag_station_creating_tag(client):
    r = client.post(
        "/api/stations/wa7pge/tags",
        json={"name": "LICW", "create": True},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["call"] == "WA7PGE"
    assert [t["name"] for t in data["tags"]] == ["LICW"]

    tags = client.get("/api/tags").json()
    assert tags == [
        {
            "id": tags[0]["id"],
            "name": "LICW",
            "description": "",
            "color": None,
            "count": 1,
        }
    ]


def test_add_missing_tag_without_create_is_404(client):
    r = client.post("/api/stations/WA7PGE/tags", json={"name": "LICW"})
    assert r.status_code == 404


def test_tag_names_are_case_insensitive(client):
    client.post("/api/tags", json={"name": "LICW"})
    assert client.post("/api/tags", json={"name": "licw"}).status_code == 409
    r = client.post("/api/stations/WA7PGE/tags", json={"name": "licw"})
    assert r.status_code == 200
    assert [t["name"] for t in r.json()["tags"]] == ["LICW"]


def test_tag_name_validation(client):
    assert client.post("/api/tags", json={"name": "   "}).status_code == 400
    assert client.post("/api/tags", json={"name": "A/B"}).status_code == 400


def test_portable_call_maps_to_base_record(client):
    client.post(
        "/api/stations/WA7PGE%2FP/tags",
        json={"name": "LICW", "create": True},
    )
    r = client.get("/api/stations/WA7PGE")
    assert r.json()["exists"] is True
    assert [t["name"] for t in r.json()["tags"]] == ["LICW"]


def test_adding_same_tag_twice_is_idempotent(client):
    for _ in range(2):
        client.post("/api/stations/WA7PGE/tags", json={"name": "LICW", "create": True})
    assert len(client.get("/api/stations/WA7PGE").json()["tags"]) == 1
    assert client.get("/api/tags").json()[0]["count"] == 1


def test_remove_tag_prunes_empty_station(client):
    client.post("/api/stations/WA7PGE/tags", json={"name": "LICW", "create": True})
    r = client.delete("/api/stations/WA7PGE/tags/LICW")
    assert r.status_code == 200
    assert r.json()["exists"] is False
    # The tag itself survives with zero stations
    assert client.get("/api/tags").json()[0]["count"] == 0


def test_remove_tag_keeps_station_with_notes(client):
    client.put("/api/stations/WA7PGE", json={"notes": "Met at Field Day"})
    client.post("/api/stations/WA7PGE/tags", json={"name": "LICW", "create": True})
    r = client.delete("/api/stations/WA7PGE/tags/LICW")
    assert r.json()["exists"] is True
    assert r.json()["notes"] == "Met at Field Day"


def test_station_notes_roundtrip_and_clear(client):
    r = client.put("/api/stations/K7ABC", json={"notes": "  Bug key, 18 wpm  "})
    assert r.json()["notes"] == "Bug key, 18 wpm"
    r = client.put("/api/stations/K7ABC", json={"notes": ""})
    assert r.json()["exists"] is False


def test_find_stations_by_tag(client):
    client.post("/api/stations/WA7PGE/tags", json={"name": "LICW", "create": True})
    client.post("/api/stations/WA7PGE/tags", json={"name": "CWOPS", "create": True})
    client.post("/api/stations/K7ABC/tags", json={"name": "LICW"})
    client.post("/api/stations/N0XYZ/tags", json={"name": "CWOPS"})

    calls = lambda r: [s["call"] for s in r.json()]  # noqa: E731
    assert calls(client.get("/api/stations?tag=LICW")) == ["K7ABC", "WA7PGE"]
    assert calls(client.get("/api/stations?tag=LICW&tag=CWOPS")) == [
        "K7ABC",
        "N0XYZ",
        "WA7PGE",
    ]
    assert calls(client.get("/api/stations?tag=LICW&tag=CWOPS&match=all")) == ["WA7PGE"]
    assert calls(client.get("/api/stations?tag=NOPE")) == []
    assert calls(client.get("/api/stations?tag=LICW&tag=NOPE&match=all")) == []
    # Each result carries its full tag list
    wa7 = [s for s in client.get("/api/stations").json() if s["call"] == "WA7PGE"][0]
    assert sorted(t["name"] for t in wa7["tags"]) == ["CWOPS", "LICW"]


def test_rename_tag(client):
    tag = client.post("/api/tags", json={"name": "LICW"}).json()
    client.post("/api/stations/WA7PGE/tags", json={"name": "LICW"})
    r = client.patch(f"/api/tags/{tag['id']}", json={"name": "Long Island CW"})
    assert r.json()["name"] == "Long Island CW"
    assert r.json()["count"] == 1
    tags = client.get("/api/stations/WA7PGE").json()["tags"]
    assert [t["name"] for t in tags] == ["Long Island CW"]


def test_rename_conflict(client):
    a = client.post("/api/tags", json={"name": "LICW"}).json()
    client.post("/api/tags", json={"name": "CWOPS"})
    r = client.patch(f"/api/tags/{a['id']}", json={"name": "cwops"})
    assert r.status_code == 409


def test_delete_tag_removes_links_and_prunes(client):
    client.post("/api/stations/WA7PGE/tags", json={"name": "LICW", "create": True})
    client.put("/api/stations/K7ABC", json={"notes": "keeps record"})
    client.post("/api/stations/K7ABC/tags", json={"name": "LICW"})
    tag_id = client.get("/api/tags").json()[0]["id"]

    assert client.delete(f"/api/tags/{tag_id}").status_code == 200
    assert client.get("/api/tags").json() == []
    assert client.get("/api/stations/WA7PGE").json()["exists"] is False
    k7 = client.get("/api/stations/K7ABC").json()
    assert k7["exists"] is True and k7["tags"] == []


# ---------------------------------------------------------------------------
# Tagged skimmer (per-tag Hunting sections)
# ---------------------------------------------------------------------------


def _tag(client, call, name):
    """Tag a station (creating the tag if needed) and return the tag id."""
    r = client.post(f"/api/stations/{call}/tags", json={"name": name, "create": True})
    return next(t["id"] for t in r.json()["tags"] if t["name"] == name)


@pytest.fixture
def fake_spot_sources(monkeypatch):
    """Stub out the live RBN cache, POTA API and QRZ prefetch."""
    seen = {}

    async def fake_build_spots(session, gdb, *, calls=None, **kwargs):
        seen["calls"] = calls
        rbn = [
            {
                "callsign": "WA7PGE/P",
                "frequency": 14045.0,
                "mode": "CW",
                "band": "20m",
                "received_at": 200.0,
                "source": "RBN",
            },
            {
                "callsign": "K7ABC",
                "frequency": 7030.0,
                "mode": "CW",
                "band": "40m",
                "received_at": 100.0,
                "source": "RBN",
            },
        ]
        return {"spots": [s for s in rbn if base_callsign(s["callsign"]) in calls]}

    async def fake_pota_spots():
        return [
            # Same station & band as an RBN spot -> merged into it
            {
                "activator": "WA7PGE/P",
                "frequency": "14045",
                "mode": "CW",
                "reference": "US-0001",
                "name": "Test Park",
                "locationDesc": "US-OR",
                "grid4": "CN85",
                "spotTime": "2026-12-08T10:00:00",
            },
            # Tagged station only on POTA -> its own entry
            {
                "activator": "N0XYZ",
                "frequency": "7250",
                "mode": "SSB",
                "reference": "US-0002",
                "name": "Other Park",
                "locationDesc": "US-WA",
                "grid4": "CN87",
                "spotTime": "2026-12-08T10:05:00",
            },
            # Not tagged -> ignored
            {
                "activator": "W1AW",
                "frequency": "14250",
                "mode": "SSB",
                "reference": "US-0003",
                "name": "x",
                "locationDesc": "US-CT",
                "grid4": "FN31",
                "spotTime": "2026-12-08T10:06:00",
            },
        ]

    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(spots_routes, "_build_spots", fake_build_spots)
    monkeypatch.setattr(spots_routes, "get_pota_spots", fake_pota_spots)
    monkeypatch.setattr(spots_routes, "_prefetch_locations", noop)
    return seen


def test_tagged_skimmer_empty_without_selected_tags(client, fake_spot_sources):
    _tag(client, "WA7PGE", "LICW")
    assert client.get("/api/spots/tagged").json() == []
    assert client.get("/api/spots/tagged?tag=999").json() == []


def test_tagged_skimmer_only_requested_tags(client, fake_spot_sources):
    licw = _tag(client, "WA7PGE", "LICW")
    friend = _tag(client, "N0XYZ", "FRIEND")
    spots = client.get(f"/api/spots/tagged?tag={licw}").json()
    assert {s["callsign"] for s in spots} == {"WA7PGE/P"}
    spots = client.get(f"/api/spots/tagged?tag={licw}&tag={friend}").json()
    assert {s["callsign"] for s in spots} == {"WA7PGE/P", "N0XYZ"}


def test_tagged_skimmer_carries_all_station_tags(client, fake_spot_sources):
    licw = _tag(client, "WA7PGE", "LICW")
    _tag(client, "WA7PGE", "CWOPS")
    (spot,) = client.get(f"/api/spots/tagged?tag={licw}").json()
    assert [t["name"] for t in spot["tags"]] == ["CWOPS", "LICW"]
    assert {"id", "name", "color"} <= set(spot["tags"][0])


def test_tagged_skimmer_merges_rbn_and_pota(client, fake_spot_sources):
    licw = _tag(client, "WA7PGE", "LICW")
    _tag(client, "N0XYZ", "LICW")
    spots = client.get(f"/api/spots/tagged?tag={licw}").json()
    assert fake_spot_sources["calls"] == {"WA7PGE", "N0XYZ"}

    by_call = {s["callsign"]: s for s in spots}
    assert set(by_call) == {"WA7PGE/P", "N0XYZ"}  # K7ABC untagged, W1AW untagged

    wa7 = by_call["WA7PGE/P"]
    assert wa7["source"] == "RBN"
    assert [t["name"] for t in wa7["tags"]] == ["LICW"]
    assert wa7["pota"]["reference"] == "US-0001"
    assert wa7["on_pota"] is True

    n0 = by_call["N0XYZ"]
    assert n0["source"] == "POTA"
    assert n0["band"] == "40m"
    assert n0["mode"] == "SSB"
    assert n0["pota"]["name"] == "Other Park"
    assert n0["on_pota"] is True
    # POTA spot times (UTC, no 'Z') become epoch seconds; newest first
    assert n0["received_at"] > wa7["received_at"]
    assert spots[0]["callsign"] == "N0XYZ"


def test_tagged_skimmer_band_filter_and_pota_toggle(client, fake_spot_sources):
    licw = _tag(client, "WA7PGE", "LICW")
    _tag(client, "N0XYZ", "LICW")
    spots = client.get(f"/api/spots/tagged?tag={licw}&band=20m").json()
    assert [s["callsign"] for s in spots] == ["WA7PGE/P"]

    spots = client.get(f"/api/spots/tagged?tag={licw}&pota=false").json()
    assert [s["callsign"] for s in spots] == ["WA7PGE/P"]
    assert spots[0]["pota"] is None
    assert spots[0]["on_pota"] is False


def test_tagged_skimmer_on_pota_is_per_station(client, monkeypatch):
    """A station activating on one band is on_pota for its other spots too."""

    async def fake_build_spots(session, gdb, *, calls=None, **kwargs):
        return {
            "spots": [
                {
                    "callsign": "WA7PGE",
                    "frequency": 7030.0,
                    "mode": "CW",
                    "band": "40m",
                    "received_at": 200.0,
                    "source": "RBN",
                },
                {
                    "callsign": "K7ABC",
                    "frequency": 7040.0,
                    "mode": "CW",
                    "band": "40m",
                    "received_at": 150.0,
                    "source": "RBN",
                },
            ]
        }

    async def fake_pota_spots():
        return [
            {
                "activator": "WA7PGE",
                "frequency": "14062",
                "mode": "CW",
                "reference": "US-0001",
                "name": "Test Park",
                "locationDesc": "US-OR",
                "grid4": "CN85",
                "spotTime": "2026-12-08T10:00:00",
            },
        ]

    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(spots_routes, "_build_spots", fake_build_spots)
    monkeypatch.setattr(spots_routes, "get_pota_spots", fake_pota_spots)
    monkeypatch.setattr(spots_routes, "_prefetch_locations", noop)

    licw = _tag(client, "WA7PGE", "LICW")
    _tag(client, "K7ABC", "LICW")
    spots = client.get(f"/api/spots/tagged?tag={licw}").json()
    flags = {(s["callsign"], s["band"]): s["on_pota"] for s in spots}
    assert flags == {
        ("WA7PGE", "40m"): True,  # RBN spot, but activating on 20m
        ("WA7PGE", "20m"): True,
        ("K7ABC", "40m"): False,
    }


def test_tagged_skimmer_does_not_merge_different_modes(client, monkeypatch):
    """A POTA SSB activation is not folded into the same station's CW RBN spot."""

    async def fake_build_spots(session, gdb, *, calls=None, **kwargs):
        return {
            "spots": [
                {
                    "callsign": "WA7PGE",
                    "frequency": 14045.0,
                    "mode": "CW",
                    "band": "20m",
                    "received_at": 200.0,
                    "source": "RBN",
                }
            ]
        }

    async def fake_pota_spots():
        return [
            {
                "activator": "WA7PGE",
                "frequency": "14250",
                "mode": "USB",
                "reference": "US-0001",
                "name": "Test Park",
                "locationDesc": "US-OR",
                "grid4": "CN85",
                "spotTime": "2026-12-08T10:00:00",
            }
        ]

    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(spots_routes, "_build_spots", fake_build_spots)
    monkeypatch.setattr(spots_routes, "get_pota_spots", fake_pota_spots)
    monkeypatch.setattr(spots_routes, "_prefetch_locations", noop)

    licw = _tag(client, "WA7PGE", "LICW")
    spots = client.get(f"/api/spots/tagged?tag={licw}").json()
    assert sorted((s["source"], s["mode"]) for s in spots) == [
        ("POTA", "USB"),
        ("RBN", "CW"),
    ]
    rbn = next(s for s in spots if s["source"] == "RBN")
    assert rbn["pota"] is None


def test_tag_color_override_set_and_clear(client):
    tag = client.post("/api/tags", json={"name": "LICW", "color": "#FF8800"}).json()
    assert tag["color"] == "#ff8800"

    # Omitting color leaves it unchanged
    r = client.patch(f"/api/tags/{tag['id']}", json={"description": "club"})
    assert r.json()["color"] == "#ff8800"

    r = client.patch(f"/api/tags/{tag['id']}", json={"color": "#00aa55"})
    assert r.json()["color"] == "#00aa55"

    # Empty string clears back to the derived color
    r = client.patch(f"/api/tags/{tag['id']}", json={"color": ""})
    assert r.json()["color"] is None

    # Station views carry the color too
    client.patch(f"/api/tags/{tag['id']}", json={"color": "#123456"})
    client.post("/api/stations/WA7PGE/tags", json={"name": "LICW"})
    assert client.get("/api/stations/WA7PGE").json()["tags"][0]["color"] == "#123456"


@pytest.mark.parametrize("bad", ["red", "#fff", "#12345g", "123456", "#1234567"])
def test_tag_color_validation(client, bad):
    assert client.post("/api/tags", json={"name": "X", "color": bad}).status_code == 400
    tag = client.post("/api/tags", json={"name": "Y"}).json()
    r = client.patch(f"/api/tags/{tag['id']}", json={"color": bad})
    assert r.status_code == 400


def _log(client, call, ts, freq="14045", mode="CW"):
    r = client.post(
        "/api/contacts/",
        json={"call": call, "freq": freq, "mode": mode, "timestamp": ts},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_station_contacts_match_base_call_newest_first(client):
    _log(client, "WA7PGE", "2026-01-01T10:00:00Z")
    _log(client, "WA7PGE/P", "2026-03-01T10:00:00Z")
    _log(client, "VE3/WA7PGE", "2026-02-01T10:00:00Z")
    _log(client, "WA7PGEX", "2026-04-01T10:00:00Z")  # different station
    _log(client, "K7ABC", "2026-05-01T10:00:00Z")

    r = client.get("/api/stations/wa7pge/contacts")
    assert r.status_code == 200
    assert [c["call"] for c in r.json()] == ["WA7PGE/P", "VE3/WA7PGE", "WA7PGE"]

    # Asking with a portable call finds the same station
    r = client.get("/api/stations/WA7PGE%2FP/contacts")
    assert len(r.json()) == 3


def test_station_contacts_empty(client):
    assert client.get("/api/stations/N0XYZ/contacts").json() == []


def test_station_contacts_include_qrz_aliases(client, monkeypatch):
    from rigbook.routes import stations as stations_routes

    async def fake_aliases(base, session, gdb):
        return {"WA7PGE": {"KK7QVJ", "WN7PGE"}}.get(base, set())

    monkeypatch.setattr(stations_routes, "qrz_alias_calls", fake_aliases)
    _log(client, "WA7PGE", "2026-03-01T10:00:00Z")
    _log(client, "KK7QVJ", "2025-01-01T10:00:00Z")
    _log(client, "KK7QVJ/P", "2025-02-01T10:00:00Z")
    _log(client, "KK7QV", "2025-03-01T10:00:00Z")  # unrelated, substring of alias

    calls = [c["call"] for c in client.get("/api/stations/WA7PGE/contacts").json()]
    assert calls == ["WA7PGE", "KK7QVJ/P", "KK7QVJ"]

    calls = [
        c["call"]
        for c in client.get("/api/stations/WA7PGE/contacts?aliases=false").json()
    ]
    assert calls == ["WA7PGE"]


@pytest.mark.asyncio
async def test_qrz_alias_calls_parses_record(monkeypatch):
    from rigbook.routes import qrz as qrz_routes
    from rigbook.routes.stations import qrz_alias_calls

    async def fake_lookup(call, session, gdb):
        # Looking up an old call returns the operator's current record
        return {"call": "WA7PGE", "aliases": "WN7PGE, KK7QVJ/P,,"}

    monkeypatch.setattr(qrz_routes, "qrz_lookup", fake_lookup)
    assert await qrz_alias_calls("KK7QVJ", None, None) == {"WA7PGE", "WN7PGE"}
    assert await qrz_alias_calls("WA7PGE", None, None) == {"WN7PGE", "KK7QVJ"}


@pytest.mark.asyncio
async def test_qrz_alias_calls_is_best_effort(monkeypatch):
    from rigbook.routes import qrz as qrz_routes
    from rigbook.routes.stations import qrz_alias_calls

    async def not_configured(call, session, gdb):
        return {"error": "Set QRZ Password in Settings"}

    async def boom(call, session, gdb):
        raise RuntimeError("network down")

    monkeypatch.setattr(qrz_routes, "qrz_lookup", not_configured)
    assert await qrz_alias_calls("WA7PGE", None, None) == set()
    monkeypatch.setattr(qrz_routes, "qrz_lookup", boom)
    assert await qrz_alias_calls("WA7PGE", None, None) == set()


# ---------------------------------------------------------------------------
# Bulk tagging
# ---------------------------------------------------------------------------


def _bulk(client, calls, tags, remove=False, dry_run=True):
    return client.post(
        "/api/tags/bulk",
        json={
            "calls": calls,
            "tags": tags,
            "remove_from_others": remove,
            "dry_run": dry_run,
        },
    )


def _tag_names(client, call):
    return sorted(t["name"] for t in client.get(f"/api/stations/{call}").json()["tags"])


def test_bulk_dry_run_changes_nothing(client):
    r = _bulk(client, "K7DEMO W1TEST, n4fake", ["LICW"])
    assert r.status_code == 200
    data = r.json()
    assert data["dry_run"] is True
    assert data["recognized"] == 3
    assert data["new_stations"] == 3
    assert data["tags"] == [
        {
            "name": "LICW",
            "exists": False,
            "add": 3,
            "already": 0,
            "remove": 0,
            "remove_calls": [],
        }
    ]
    assert client.get("/api/tags").json() == []
    assert client.get("/api/stations").json() == []


def test_bulk_apply_creates_tags_and_stations(client):
    _tag(client, "K7DEMO", "LICW")
    client.put("/api/stations/W1TEST", json={"notes": "existing station"})
    r = _bulk(
        client, "K7DEMO\nW1TEST\nN4FAKE/P\nnot-a-call", ["licw", "CWops"], dry_run=False
    )
    data = r.json()
    assert data["dry_run"] is False
    assert data["calls"] == ["K7DEMO", "W1TEST", "N4FAKE"]
    assert data["ignored"] == ["NOT-A-CALL"]
    assert data["new_stations"] == 1  # only N4FAKE was new
    by_name = {t["name"]: t for t in data["tags"]}
    assert by_name["LICW"] == {
        "name": "LICW",
        "exists": True,
        "add": 2,
        "already": 1,
        "remove": 0,
        "remove_calls": [],
    }
    assert by_name["CWops"]["exists"] is False and by_name["CWops"]["add"] == 3

    for call in ("K7DEMO", "W1TEST", "N4FAKE"):
        assert _tag_names(client, call) == ["CWops", "LICW"]
    assert client.get("/api/stations/W1TEST").json()["notes"] == "existing station"
    counts = {t["name"]: t["count"] for t in client.get("/api/tags").json()}
    assert counts == {"CWops": 3, "LICW": 3}


def test_bulk_apply_is_idempotent(client):
    _bulk(client, "K7DEMO W1TEST", ["LICW"], dry_run=False)
    data = _bulk(client, "K7DEMO W1TEST", ["LICW"], dry_run=False).json()
    assert data["tags"][0]["add"] == 0 and data["tags"][0]["already"] == 2
    assert client.get("/api/tags").json()[0]["count"] == 2


def test_bulk_remove_from_others(client):
    for call in ("K7DEMO", "W1TEST", "N4FAKE", "AC0DEMO"):
        _tag(client, call, "LICW")
    _tag(client, "N4FAKE", "FISTS")  # keeps its other tag
    client.put("/api/stations/AC0DEMO", json={"notes": "keep me"})

    preview = _bulk(client, "K7DEMO KD9SMPL", ["LICW"], remove=True).json()
    t = preview["tags"][0]
    assert (t["add"], t["already"], t["remove"]) == (1, 1, 3)
    assert t["remove_calls"] == ["AC0DEMO", "N4FAKE", "W1TEST"]
    assert client.get("/api/tags").json()[1]["count"] == 4  # dry run: unchanged

    _bulk(client, "K7DEMO KD9SMPL", ["LICW"], remove=True, dry_run=False)
    licw = [s["call"] for s in client.get("/api/stations?tag=LICW").json()]
    assert licw == ["K7DEMO", "KD9SMPL"]
    # W1TEST lost its only tag -> pruned; N4FAKE keeps FISTS; AC0DEMO keeps its notes
    assert client.get("/api/stations/W1TEST").json()["exists"] is False
    assert _tag_names(client, "N4FAKE") == ["FISTS"]
    ac0 = client.get("/api/stations/AC0DEMO").json()
    assert ac0["exists"] is True and ac0["tags"] == []


def test_bulk_remove_only_touches_listed_tags(client):
    _tag(client, "W1TEST", "LICW")
    _tag(client, "W1TEST", "CWops")
    _bulk(client, "K7DEMO", ["LICW"], remove=True, dry_run=False)
    assert _tag_names(client, "W1TEST") == ["CWops"]


def test_bulk_large_list(client):
    calls = [
        f"K{d}{a}{b}{c}"
        for d in range(10)
        for a in "ABCDE"
        for b in "FGHIJ"
        for c in "KLMN"
    ]
    assert len(calls) == 1000
    data = _bulk(client, "\n".join(calls), ["BIGLIST"], dry_run=False).json()
    assert data["recognized"] == 1000 and data["tags"][0]["add"] == 1000
    assert client.get("/api/tags").json()[0]["count"] == 1000
    data = _bulk(
        client, "\n".join(calls[:10]), ["BIGLIST"], remove=True, dry_run=False
    ).json()
    assert data["tags"][0]["remove"] == 990
    assert client.get("/api/tags").json()[0]["count"] == 10


def test_bulk_errors(client):
    assert _bulk(client, "no calls here", ["LICW"]).status_code == 400
    assert _bulk(client, "K7DEMO", []).status_code == 400
    assert _bulk(client, "K7DEMO", ["  "]).status_code == 400
    assert _bulk(client, "K7DEMO", ["A/B"]).status_code == 400
