"""Ordnet Koordinaten der politischen Gemeinde und dem Kanton zu (swisstopo, geo.admin.ch).

Ergebnisse werden pro ~100 m-Raster in der Datenbank zwischengespeichert, damit
jede Lage nur einmal abgefragt wird.
"""
from __future__ import annotations

import logging
import sqlite3

from .http import Http

log = logging.getLogger(__name__)

IDENTIFY_URL = "https://api3.geo.admin.ch/rest/services/api/MapServer/identify"
LAYER = "all:ch.swisstopo.swissboundaries3d-gemeinde-flaeche.fill"


class GeoResolver:
    def __init__(self, conn: sqlite3.Connection, http: Http):
        self.conn = conn
        self.http = http
        self.lookups = 0

    @staticmethod
    def key(lat: float, lon: float) -> str:
        return f"{lat:.3f},{lon:.3f}"

    def resolve(self, lat: float, lon: float) -> tuple[str | None, str | None, int | None] | None:
        k = self.key(lat, lon)
        row = self.conn.execute(
            "SELECT kanton, gemeinde, bfs FROM geo_cache WHERE key = ?", (k,)).fetchone()
        if row:
            return row[0], row[1], row[2]
        rlat, rlon = (float(x) for x in k.split(","))
        try:
            data = self.http.get_json(IDENTIFY_URL, params={
                "geometry": f"{rlon},{rlat}",
                "geometryType": "esriGeometryPoint",
                "layers": LAYER,
                "sr": "4326",
                "tolerance": "0",
                "returnGeometry": "false",
            })
        except Exception as e:  # Fehler nicht cachen, nächster Lauf versucht es erneut
            log.warning("Geo-Abfrage fehlgeschlagen für %s: %s", k, e)
            return None
        self.lookups += 1
        res = parse_identify(data)
        self.conn.execute(
            "INSERT OR REPLACE INTO geo_cache(key, kanton, gemeinde, bfs) VALUES (?,?,?,?)",
            (k, *res))
        return res


def parse_identify(data: dict) -> tuple[str | None, str | None, int | None]:
    results = [r for r in (data or {}).get("results", []) if isinstance(r.get("attributes"), dict)]
    if not results:
        return None, None, None  # z.B. Punkt im See oder ausserhalb der Schweiz
    current = [r for r in results if r["attributes"].get("is_current_jahr")]
    if not current:
        current = sorted(results, key=lambda r: r["attributes"].get("jahr") or 0)[-1:]
    a = current[0]["attributes"]
    return a.get("kanton"), a.get("gemname") or a.get("label"), a.get("gde_nr")
