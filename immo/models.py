"""Einheitliches Datenmodell für Inserate aus allen Quellen."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields

OFFER_TYPES = ("RENT", "SALE")
CATEGORIES = ("APARTMENT", "HOUSE", "ROOM", "COMMERCIAL", "PARKING", "PLOT", "OTHER")


@dataclass
class Listing:
    source: str
    source_id: str
    url: str | None = None
    offer_type: str | None = None      # RENT | SALE
    category: str | None = None        # siehe CATEGORIES
    object_type: str | None = None     # Rohwert der Quelle, z.B. SINGLE_HOUSE
    title: str | None = None
    rooms: float | None = None
    living_area: float | None = None   # m²
    floor: int | None = None
    year_built: int | None = None
    year_renovated: int | None = None
    street: str | None = None
    zipcode: str | None = None
    city: str | None = None
    lat: float | None = None
    lon: float | None = None
    price: float | None = None         # RENT: CHF/Monat brutto, SALE: Kaufpreis CHF
    rent_net: float | None = None
    rent_charges: float | None = None
    published: str | None = None       # ISO-Datum der Quelle
    agency: str | None = None
    # wird in der Pipeline ergänzt
    kanton: str | None = None
    gemeinde: str | None = None
    gemeinde_bfs: int | None = None

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.source_id}"

    @property
    def price_per_m2(self) -> float | None:
        """RENT: CHF pro m² und Jahr, SALE: CHF pro m²."""
        if not self.price or not self.living_area or self.living_area < 8:
            return None
        if self.offer_type == "RENT":
            return round(self.price * 12 / self.living_area, 1)
        return round(self.price / self.living_area, 1)

    def to_row(self) -> dict:
        d = asdict(self)
        d["uid"] = self.uid
        d["price_per_m2"] = self.price_per_m2
        return d


LISTING_FIELDS = [f.name for f in fields(Listing)]


def to_float(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        if isinstance(v, str):
            v = v.replace("'", "").replace("’", "").replace(",", ".").strip()
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f


def to_int(v) -> int | None:
    f = to_float(v)
    return int(f) if f is not None else None
