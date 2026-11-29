"""Exportiert die Datenbank als statische Dateien für die Karte (GitHub Pages)."""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from .db import now_iso
from .dedupe import find_duplicates


def export(db_path: str, out_dir: str, removed_days: int = 730, demo: bool = False) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    latest = conn.execute("SELECT MAX(last_seen) FROM listings").fetchone()[0] or date.today().isoformat()
    cutoff = (date.fromisoformat(latest) - timedelta(days=removed_days)).isoformat()
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM listings WHERE lat IS NOT NULL AND (active = 1 OR removed_at >= ?)", (cutoff,))]

    history: dict[str, list] = defaultdict(list)
    for h in conn.execute("SELECT uid, date, price FROM price_history ORDER BY uid, date"):
        history[h["uid"]].append([h["date"], h["price"]])

    dups = find_duplicates([r for r in rows if r["active"]])
    features = []
    for r in rows:
        p = {
            "id": r["uid"], "s": r["source"], "u": r["url"], "o": r["offer_type"], "c": r["category"],
            "t": r["title"], "r": r["rooms"], "a": r["living_area"], "p": r["price"], "pm": r["price_per_m2"],
            "z": r["zipcode"], "ci": r["city"], "g": r["gemeinde"], "k": r["kanton"], "y": r["year_built"],
            "f": r["first_seen"], "l": r["last_seen"], "x": r["removed_at"], "ag": r["agency"],
        }
        h = history.get(r["uid"], [])
        if len(h) > 1:
            p["h"] = h
        if r["uid"] in dups:
            p["d"] = dups[r["uid"]]
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(r["lon"], 5), round(r["lat"], 5)]},
            "properties": {k: v for k, v in p.items() if v is not None},
        })
    _write(out / "listings.geojson", {"type": "FeatureCollection", "features": features})

    # Statistik: Kanton täglich, Gemeinden monatlich (hält die Datei klein)
    canton_daily = [dict(r) for r in conn.execute(
        "SELECT date, kanton, offer_type, category, n_active, n_new, n_removed, median_price, median_price_m2 "
        "FROM daily_stats WHERE gemeinde = '*' ORDER BY date")]
    gem_monthly = [dict(r) for r in conn.execute(
        "SELECT substr(date,1,7) AS month, kanton, gemeinde, offer_type, category, "
        "ROUND(AVG(n_active)) AS n_active, SUM(n_new) AS n_new, ROUND(AVG(median_price_m2),1) AS median_price_m2, "
        "ROUND(AVG(median_price)) AS median_price "
        "FROM daily_stats WHERE gemeinde != '*' GROUP BY month, kanton, gemeinde, offer_type, category ORDER BY month")]
    dom = [dict(r) for r in conn.execute(
        "SELECT kanton, offer_type, category, COUNT(*) AS n, "
        "ROUND(AVG(julianday(removed_at) - julianday(first_seen)),1) AS avg_days "
        "FROM listings WHERE active = 0 AND removed_at IS NOT NULL GROUP BY kanton, offer_type, category")]
    _write(out / "stats.json", {"canton_daily": canton_daily, "gemeinde_monthly": gem_monthly, "days_on_market": dom})

    runs = [dict(r) for r in conn.execute(
        "SELECT source, started, finished, fetched, kept, new, price_changes, removed, complete, error "
        "FROM runs ORDER BY id DESC LIMIT 20")]
    meta = {
        "generated": now_iso(), "latest_data": latest, "demo": demo,
        "active": conn.execute("SELECT COUNT(*) FROM listings WHERE active = 1").fetchone()[0],
        "total": conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0],
        "duplicates": len(dups),
        "sources": [r[0] for r in conn.execute("SELECT DISTINCT source FROM listings ORDER BY 1")],
        "runs": runs,
    }
    _write(out / "meta.json", meta)
    conn.close()
    return {"features": len(features), **{k: meta[k] for k in ("active", "total", "duplicates")}}


def _write(path: Path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
