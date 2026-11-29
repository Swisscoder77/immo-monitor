"""Täglicher Lauf: alle Quellen abfragen, Gemeinde zuordnen, speichern, Statistik rechnen."""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from . import db
from .geo import GeoResolver
from .http import Http
from .models import Listing
from .sources import REGISTRY

log = logging.getLogger(__name__)


def today_ch() -> str:
    return datetime.now(ZoneInfo("Europe/Zurich")).date().isoformat()


def run(config: dict, db_path: str, only: list[str] | None = None, today: str | None = None) -> list[dict]:
    today = today or today_ch()
    settings = config.get("settings", {})
    ua = settings.get("user_agent", "immo-monitor/1.0")
    regions = config["regions"]
    allowed = {r["kanton"] for r in regions}
    conn = db.connect(db_path)
    geo = GeoResolver(conn, Http(ua, min_interval=float(settings.get("geo_min_interval", 0.2))))
    summary = []

    for name, scfg in (config.get("sources") or {}).items():
        if not scfg or not scfg.get("enabled", False) or (only and name not in only):
            continue
        cls = REGISTRY.get(name)
        if cls is None:
            log.error("Unbekannte Quelle in config.yaml: %s", name)
            continue
        http = Http(ua, min_interval=float(scfg.get("min_interval", 0.5)))
        src = cls(scfg, regions, http)
        run_id = db.start_run(conn, name)
        fetched, kept = 0, []
        try:
            for l in src.fetch():
                fetched += 1
                if locate(l, geo, conn) in allowed:
                    kept.append(l)
                if fetched % 500 == 0:
                    conn.commit()
                    log.info("%s: %d gelesen, %d im Gebiet", name, fetched, len(kept))
        except Exception as e:
            log.exception("Quelle %s abgebrochen", name)
            src.complete = False
            src.errors.append(str(e))

        counts = {"new": 0, "price_changes": 0, "removed": 0, "reactivated": 0}
        groups: dict[str, list[Listing]] = {}
        for l in kept:
            groups.setdefault(l.source, []).append(l)
        for sub, items in groups.items():
            c = db.upsert_listings(conn, sub, items, today, complete=src.complete,
                                   grace_runs=int(settings.get("removal_grace_runs", 2)))
            for k in counts:
                counts[k] += c[k]
        db.finish_run(conn, run_id, fetched=fetched, kept=len(kept), complete=int(src.complete),
                      error="; ".join(src.errors)[:2000] or None, **counts)
        info = {"source": name, "fetched": fetched, "kept": len(kept), "complete": src.complete,
                "requests": http.requests_made, **counts}
        log.info("Fertig: %s", info)
        summary.append(info)

    db.compute_daily_stats(conn, today)
    conn.commit()
    log.info("Geo-Abfragen neu: %d", geo.lookups)
    conn.close()
    return summary


def locate(l: Listing, geo: GeoResolver, conn) -> str | None:
    """Setzt Kanton und Gemeinde. Ohne Koordinaten: über bereits bekannte Inserate derselben PLZ."""
    if l.lat is not None and l.lon is not None:
        res = geo.resolve(l.lat, l.lon)
        if res:
            l.kanton, l.gemeinde, l.gemeinde_bfs = res
    if l.kanton is None and l.zipcode:
        row = conn.execute(
            "SELECT kanton, gemeinde, gemeinde_bfs, COUNT(*) n FROM listings WHERE zipcode = ? AND kanton IS NOT NULL "
            "GROUP BY kanton, gemeinde ORDER BY n DESC LIMIT 1", (l.zipcode,)).fetchone()
        if row:
            l.kanton, l.gemeinde, l.gemeinde_bfs = row["kanton"], row["gemeinde"], row["gemeinde_bfs"]
    return l.kanton
