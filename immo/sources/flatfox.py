"""Flatfox (flatfox.ch) über die öffentliche JSON-API.

Ablauf:
1. `/api/v1/pin/` liefert alle Inserate in einem Kartenausschnitt (nur ID, Koordinaten, Preis).
   Ist der Ausschnitt voll, wird er in vier Teile zerlegt, bis jeder Teil vollständig ist.
2. `/api/v1/public-listing/?limit=100&offset=…` wird komplett durchgeblättert (ganze Schweiz,
   Filter werden von der API ignoriert); behalten werden nur die pk aus Schritt 1.
3. pk, die beim Blättern nicht auftauchten (z.B. weil sich die Liste währenddessen verschoben hat),
   werden einzeln mit `?pk=X` nachgeladen – die API beachtet nur einen pk-Parameter pro Anfrage.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator

from ..models import Listing, to_float, to_int
from .base import Source

log = logging.getLogger(__name__)

CATEGORY_MAP = {
    "APARTMENT": "APARTMENT", "HOUSE": "HOUSE", "SHARED": "ROOM",
    "PARK": "PARKING", "PARKING": "PARKING",
    "INDUSTRY": "COMMERCIAL", "COMMERCIAL": "COMMERCIAL", "GASTRO": "COMMERCIAL", "OFFICE": "COMMERCIAL",
    "PROPERTY": "PLOT", "PLOT": "PLOT",
}


class FlatfoxSource(Source):
    name = "flatfox"

    @property
    def base(self) -> str:
        return self.cfg.get("base_url", "https://flatfox.ch").rstrip("/")

    def fetch(self) -> Iterator[Listing]:
        pks: set[int] = set()
        ok = True
        for region in self.regions:
            try:
                found = self.collect_pins(region["bbox"])
                log.info("Flatfox %s: %d Inserate", region["name"], len(found))
                pks |= found
            except Exception as e:
                ok = False
                self.errors.append(f"pins {region['name']}: {e}")
                log.exception("Pin-Abfrage fehlgeschlagen für %s", region["name"])
        details_ok = True
        for listing in self.fetch_details(sorted(pks)):
            if listing is None:
                details_ok = False
                continue
            yield listing
        self.complete = ok and details_ok

    # --- Schritt 1: IDs über Kartenausschnitte -------------------------------------------
    def collect_pins(self, bbox: dict, depth: int = 0) -> set[int]:
        max_pins = int(self.cfg.get("max_pins", 400))
        pins = self.http.get_json(f"{self.base}/api/v1/pin/", params={
            "north": bbox["north"], "south": bbox["south"],
            "east": bbox["east"], "west": bbox["west"], "max_count": max_pins,
        })
        if len(pins) < max_pins or depth >= int(self.cfg.get("max_depth", 8)):
            if len(pins) >= max_pins:
                log.warning("Ausschnitt %s auch nach %d Teilungen voll", bbox, depth)
            return {p["pk"] for p in pins if "pk" in p}
        mid_lat = (bbox["north"] + bbox["south"]) / 2
        mid_lon = (bbox["east"] + bbox["west"]) / 2
        out: set[int] = set()
        for south, north in ((bbox["south"], mid_lat), (mid_lat, bbox["north"])):
            for west, east in ((bbox["west"], mid_lon), (mid_lon, bbox["east"])):
                out |= self.collect_pins({"south": south, "north": north, "west": west, "east": east}, depth + 1)
        return out

    # --- Schritt 2: Details durch Blättern ----------------------------------------------
    def fetch_details(self, pks: list[int]) -> Iterator[Listing | None]:
        wanted = set(pks)
        if not wanted:
            return
        page_size = 100  # Maximum der API
        max_pages = int(self.cfg.get("max_pages", 2000))
        max_single = int(self.cfg.get("max_single", 1500))
        url = f"{self.base}/api/v1/public-listing/"
        found: set[int] = set()
        count: int | None = None
        failures_in_row = 0
        page = 0
        while page < max_pages:
            offset = page * page_size
            page += 1
            try:
                data = self.http.get_json(url, params={"limit": page_size, "offset": offset})
                failures_in_row = 0
            except Exception as e:
                self.errors.append(f"details offset {offset}: {e}")
                log.warning("Seite offset=%d fehlgeschlagen: %s", offset, e)
                yield None  # Lauf unvollständig
                failures_in_row += 1
                if (count is not None and offset + page_size >= count) or failures_in_row >= 5:
                    break
                continue
            if isinstance(data, dict):
                count = to_int(data.get("count")) or count
                results = data.get("results") or []
                has_next = bool(data.get("next"))
            else:
                results, has_next = data or [], False
            for r in results:
                pk = r.get("pk") if isinstance(r, dict) else None
                if pk in wanted and pk not in found:
                    found.add(pk)
                    l = parse_listing(r, self.base)
                    if l:
                        yield l
            if page % 50 == 0:
                log.info("Flatfox Details: %d Seiten, %d/%d gefunden", page, len(found), len(wanted))
            if not has_next or not results:
                break
        else:
            self.errors.append(f"details: Sicherheitslimit von {max_pages} Seiten erreicht")
            log.warning("Sicherheitslimit von %d Seiten erreicht", max_pages)
            yield None
        log.info("Flatfox Details: %d Seiten, %d/%d gefunden", page, len(found), len(wanted))

        # --- Schritt 3: Fehlende einzeln nachladen ---
        missing = sorted(wanted - found)
        if len(missing) > max_single:
            self.errors.append(f"details: {len(missing)} fehlende Inserate, nur {max_single} nachgeladen")
            log.warning("%d Inserate fehlen, lade nur %d einzeln nach", len(missing), max_single)
            yield None  # nichts fälschlich als entfernt markieren
            missing = missing[:max_single]
        if missing:
            log.info("Flatfox Details: lade %d fehlende Inserate einzeln", len(missing))
        for pk in missing:
            try:
                raw = self._query_one(pk)
            except Exception as e:
                self.errors.append(f"details pk {pk}: {e}")
                log.warning("Einzelabfrage pk=%s fehlgeschlagen: %s", pk, e)
                yield None
                continue
            if raw is None:
                continue  # inzwischen offline
            l = parse_listing(raw, self.base)
            if l:
                yield l

    def _query_one(self, pk: int) -> dict | None:
        data = self.http.get_json(f"{self.base}/api/v1/public-listing/", params={"pk": pk, "limit": 1})
        results = data.get("results", []) if isinstance(data, dict) else (data or [])
        for r in results:
            if isinstance(r, dict) and r.get("pk") == pk:
                return r
        return None


def parse_listing(r: dict, base: str = "https://flatfox.ch") -> Listing | None:
    if r.get("status") not in (None, "act"):
        return None
    offer = (r.get("offer_type") or "").upper() or None
    area = to_float(r.get("surface_living")) or to_float(r.get("livingspace")) or to_float(r.get("space_display"))
    price, rent_net, rent_charges = _price(r, offer, area)
    agency = (r.get("agency") or {}).get("name") or None
    url = r.get("url")
    return Listing(
        source="flatfox",
        source_id=str(r["pk"]),
        url=f"{base}{url}" if url and url.startswith("/") else url,
        offer_type=offer,
        category=CATEGORY_MAP.get((r.get("object_category") or "").upper(), "OTHER"),
        object_type=r.get("object_type"),
        title=r.get("short_title") or r.get("public_title"),
        rooms=to_float(r.get("number_of_rooms")),
        living_area=area,
        floor=to_int(r.get("floor")),
        year_built=to_int(r.get("year_built")),
        year_renovated=to_int(r.get("year_renovated")),
        street=r.get("street"),
        zipcode=str(r["zipcode"]) if r.get("zipcode") else None,
        city=r.get("city"),
        lat=to_float(r.get("latitude")),
        lon=to_float(r.get("longitude")),
        price=price,
        rent_net=rent_net,
        rent_charges=rent_charges,
        published=(r.get("published") or "")[:10] or None,
        agency=agency,
    )


def _price(r: dict, offer: str | None, area: float | None):
    """Normalisiert auf CHF/Monat (Miete) bzw. Kaufpreis CHF."""
    unit = (r.get("price_unit") or "").lower()
    display = to_float(r.get("price_display"))
    if offer == "SALE":
        return to_float(r.get("selling_price")) or display, None, None
    net, charges, gross = (to_float(r.get(k)) for k in ("rent_net", "rent_charges", "rent_gross"))
    price = gross or (net + charges if net and charges else None) or display or net

    def monthly(v):
        if v is None:
            return None
        if unit == "yearly":
            return round(v / 12, 2)
        if unit in ("yearlym2", "yearly_m2"):
            return round(v * area / 12, 2) if area else None
        if unit in ("monthlym2", "monthly_m2"):
            return round(v * area, 2) if area else None
        return v

    return monthly(price), monthly(net), monthly(charges)
