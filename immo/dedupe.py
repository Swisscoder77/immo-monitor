"""Erkennt dasselbe Objekt, wenn es auf mehreren Portalen inseriert ist."""
from __future__ import annotations


def property_key(l) -> str | None:
    """Schlüssel aus Angebotsart, Kategorie, PLZ, Zimmerzahl und Fläche (auf 3 m² gerundet).

    Zwei Inserate mit gleichem Schlüssel aus *verschiedenen* Quellen gelten als Duplikat.
    Innerhalb einer Quelle wird nicht zusammengeführt, weil gleich grosse Wohnungen
    im selben Haus sonst verschmelzen würden.
    """
    if not (l.zipcode and l.rooms and l.living_area and l.offer_type):
        return None
    return f"{l.offer_type}|{l.category}|{l.zipcode}|{l.rooms:g}|{round(l.living_area / 3)}"


SOURCE_PRIORITY = ["flatfox", "csv", "apify"]


def _prio(source: str) -> int:
    base = source.split(":")[0]
    return SOURCE_PRIORITY.index(base) if base in SOURCE_PRIORITY else len(SOURCE_PRIORITY)


def find_duplicates(rows: list[dict]) -> dict[str, str]:
    """Gibt {uid_duplikat: uid_original} zurück. Preise müssen innerhalb von 5 % liegen."""
    by_key: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("property_key"):
            by_key.setdefault(r["property_key"], []).append(r)
    dup: dict[str, str] = {}
    for group in by_key.values():
        if len({r["source"] for r in group}) < 2:
            continue
        group.sort(key=lambda r: (_prio(r["source"]), r["first_seen"]))
        primaries: list[dict] = []
        for r in group:
            match = next((p for p in primaries if p["source"] != r["source"] and _close(p["price"], r["price"])), None)
            if match:
                dup[r["uid"]] = match["uid"]
            else:
                primaries.append(r)
    return dup


def _close(a, b, tol=0.05) -> bool:
    if not a or not b:
        return a == b
    return abs(a - b) / max(a, b) <= tol
