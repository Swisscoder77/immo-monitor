import json

from immo import db, export
from immo.dedupe import find_duplicates, property_key
from immo.geo import parse_identify
from immo.models import Listing
from immo.sources.apify import map_item
from immo.sources.flatfox import FlatfoxSource, parse_listing

FLATFOX_RAW = {
    "pk": 86590107, "status": "act", "url": "/de/wohnung/6340-baar/86590107/",
    "offer_type": "RENT", "object_category": "APARTMENT", "object_type": "APARTMENT",
    "price_display": 3500, "price_display_type": "TOTAL", "price_unit": "monthly",
    "rent_net": 3200, "rent_charges": 300, "rent_gross": 3500,
    "short_title": "4.5 Zimmer-Wohnung", "number_of_rooms": "4.5", "surface_living": 104,
    "zipcode": 6340, "city": "Baar", "latitude": 47.196, "longitude": 8.529,
    "published": "2026-11-28T14:49:45.778380+01:00", "agency": {"name": "Muster AG"},
}


def L(**kw):
    base = dict(source="flatfox", source_id="1", offer_type="RENT", category="APARTMENT",
                rooms=3.5, living_area=90, zipcode="6340", price=3000, lat=47.2, lon=8.5,
                kanton="ZG", gemeinde="Baar")
    base.update(kw)
    return Listing(**base)


def test_parse_flatfox():
    l = parse_listing(FLATFOX_RAW)
    assert l.uid == "flatfox:86590107"
    assert l.price == 3500 and l.rent_net == 3200
    assert l.rooms == 4.5 and l.living_area == 104
    assert l.zipcode == "6340" and l.published == "2026-11-28"
    assert l.url == "https://flatfox.ch/de/wohnung/6340-baar/86590107/"
    assert l.price_per_m2 == round(3500 * 12 / 104, 1)


def test_flatfox_yearly_m2_and_inactive():
    raw = dict(FLATFOX_RAW, price_unit="yearlym2", rent_gross=None, rent_net=None, rent_charges=None,
               price_display=300, surface_living=200, object_category="INDUSTRY")
    l = parse_listing(raw)
    assert l.price == 5000 and l.category == "COMMERCIAL"
    assert parse_listing(dict(FLATFOX_RAW, status="dis")) is None


class FakeHttp:
    """Simuliert die Flatfox-API.

    Pins: 1000 Punkte gleichmässig verteilt.
    public-listing: 250 Inserate (pk 0–249), blätterbar mit limit/offset; pk 123 fehlt beim
    Blättern (z.B. weil sich die Liste verschoben hat), ist aber per ?pk= abrufbar.
    """
    def __init__(self):
        self.pts = [{"pk": i, "lat": 47 + (i % 40) / 100, "lon": 8 + (i // 40) / 100} for i in range(1000)]
        self.listings = list(range(250))
        self.hidden = {123}
        self.calls = 0
        self.page_calls = 0
        self.single_calls = 0

    def get_json(self, url, params=None):
        self.calls += 1
        if url.endswith("/pin/"):
            p = params
            hits = [{"pk": x["pk"]} for x in self.pts
                    if p["south"] <= x["lat"] < p["north"] and p["west"] <= x["lon"] < p["east"]]
            return hits[: p["max_count"]]
        if "pk" in params:
            self.single_calls += 1
            pk = params["pk"]
            return {"count": int(pk in self.listings),
                    "results": [dict(FLATFOX_RAW, pk=pk)] if pk in self.listings else []}
        self.page_calls += 1
        limit, offset = min(int(params["limit"]), 100), int(params["offset"])
        visible = [pk for pk in self.listings if pk not in self.hidden]
        page = visible[offset:offset + limit]
        nxt = f"{url}?limit={limit}&offset={offset + limit}" if offset + limit < len(visible) else None
        return {"count": len(visible), "next": nxt, "previous": None,
                "results": [dict(FLATFOX_RAW, pk=pk) for pk in page]}


def test_flatfox_tiling():
    http = FakeHttp()
    src = FlatfoxSource({"max_pins": 100}, [], http)
    pks = src.collect_pins({"south": 47, "north": 47.41, "west": 8, "east": 8.26})
    assert len(pks) == 1000


def test_flatfox_details_paging_and_single_fallback():
    http = FakeHttp()
    src = FlatfoxSource({}, [], http)
    wanted = [5, 99, 100, 123, 200, 249, 5000]  # 123 fehlt beim Blättern, 5000 existiert nicht
    got = list(src.fetch_details(wanted))
    assert None not in got
    assert sorted(int(l.source_id) for l in got) == [5, 99, 100, 123, 200, 249]
    assert http.page_calls == 3          # 249 sichtbare Inserate à 100 pro Seite
    assert http.single_calls == 2        # 123 nachgeladen, 5000 versucht und ignoriert
    assert http.calls == 5
    assert src.errors == []


def test_flatfox_details_too_many_missing_marks_incomplete():
    http = FakeHttp()
    src = FlatfoxSource({"max_single": 1}, [], http)
    got = list(src.fetch_details([1, 123, 5000]))
    assert got[0] is not None and got[0].source_id == "1"
    assert None in got                   # Lauf als unvollständig markiert
    assert http.single_calls == 1


def test_upsert_lifecycle(tmp_path):
    conn = db.connect(str(tmp_path / "t.sqlite"))
    a, b = L(source_id="a"), L(source_id="b", price=2000)
    c = db.upsert_listings(conn, "flatfox", [a, b], "2026-01-01", complete=True)
    assert c["new"] == 2
    a.price = 2900
    c = db.upsert_listings(conn, "flatfox", [a], "2026-01-02", complete=True, grace_runs=2)
    assert c["price_changes"] == 1 and c["removed"] == 0
    c = db.upsert_listings(conn, "flatfox", [a], "2026-01-03", complete=True, grace_runs=2)
    assert c["removed"] == 1
    # unvollständiger Lauf entfernt nichts
    c = db.upsert_listings(conn, "flatfox", [], "2026-01-04", complete=False)
    assert c["removed"] == 0
    c = db.upsert_listings(conn, "flatfox", [b], "2026-01-05", complete=True)
    assert c["reactivated"] == 1
    hist = conn.execute("SELECT date, price FROM price_history WHERE uid='flatfox:a' ORDER BY date").fetchall()
    assert [tuple(h) for h in hist] == [("2026-01-01", 3000), ("2026-01-02", 2900)]
    db.compute_daily_stats(conn, "2026-01-05")
    row = conn.execute("SELECT n_active FROM daily_stats WHERE gemeinde='*' AND kanton='ZG'").fetchone()
    assert row[0] == 2


def test_duplicates_across_sources():
    rows = [
        {"uid": "flatfox:1", "source": "flatfox", "first_seen": "2026-01-02", "price": 3000,
         "property_key": property_key(L())},
        {"uid": "apify:homegate:9", "source": "apify:homegate", "first_seen": "2026-01-01", "price": 3050,
         "property_key": property_key(L())},
        {"uid": "flatfox:2", "source": "flatfox", "first_seen": "2026-01-01", "price": 3000,
         "property_key": property_key(L())},
    ]
    assert find_duplicates(rows) == {"apify:homegate:9": "flatfox:2"}


def test_apify_mapping():
    item = {"id": 77, "address": {"postalCode": "8004", "geoCoordinates": {"latitude": "47.37", "longitude": 8.52}},
            "offerType": "rent", "numberOfRooms": "3,5", "prices": {"rent": {"gross": "2'950"}}}
    actor = {"map": {"source_id": "id", "zipcode": "address.postalCode", "lat": "address.geoCoordinates.latitude",
                     "lon": "address.geoCoordinates.longitude", "offer_type": "offerType",
                     "rooms": ["rooms", "numberOfRooms"], "price": "prices.rent.gross"},
             "value_map": {"offer_type": {"rent": "RENT"}}}
    l = map_item(item, actor, "apify:homegate")
    assert (l.source_id, l.zipcode, l.lat, l.rooms, l.price, l.offer_type) == ("77", "8004", 47.37, 3.5, 2950, "RENT")


def test_parse_identify_picks_current():
    data = {"results": [
        {"attributes": {"gemname": "Alt", "kanton": "ZG", "gde_nr": 1, "jahr": 1990, "is_current_jahr": False}},
        {"attributes": {"gemname": "Baar", "kanton": "ZG", "gde_nr": 1701, "jahr": 2026, "is_current_jahr": True}},
    ]}
    assert parse_identify(data) == ("ZG", "Baar", 1701)
    assert parse_identify({"results": []}) == (None, None, None)


def test_export(tmp_path):
    p = str(tmp_path / "t.sqlite")
    conn = db.connect(p)
    a = L(source_id="a")
    db.upsert_listings(conn, "flatfox", [a], "2026-01-01", complete=True)
    a.price = 2800
    db.upsert_listings(conn, "flatfox", [a], "2026-01-02", complete=True)
    db.compute_daily_stats(conn, "2026-01-02")
    conn.close()
    res = export.export(p, str(tmp_path / "out"))
    assert res["features"] == 1
    gj = json.loads((tmp_path / "out" / "listings.geojson").read_text())
    assert gj["features"][0]["properties"]["h"] == [["2026-01-01", 3000], ["2026-01-02", 2800]]
