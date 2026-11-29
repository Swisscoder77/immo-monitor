"""SQLite-Speicher: aktueller Stand, Preisverlauf, Läufe und Tagesstatistik.

Die Datenbank speichert Ereignisse statt täglicher Vollkopien: Ein Inserat steht
einmal in `listings`, und `price_history` bekommt nur dann eine Zeile, wenn sich
der Preis ändert. So bleibt die Datei auch nach Jahren klein.
"""
from __future__ import annotations

import sqlite3
import statistics
from datetime import datetime, timezone

from .dedupe import property_key
from .models import Listing

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    uid TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT, offer_type TEXT, category TEXT, object_type TEXT, title TEXT,
    rooms REAL, living_area REAL, floor INTEGER, year_built INTEGER, year_renovated INTEGER,
    street TEXT, zipcode TEXT, city TEXT, lat REAL, lon REAL,
    kanton TEXT, gemeinde TEXT, gemeinde_bfs INTEGER,
    price REAL, rent_net REAL, rent_charges REAL, price_per_m2 REAL,
    published TEXT, agency TEXT,
    property_key TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    removed_at TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    missed_runs INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_listings_source_active ON listings(source, active);
CREATE INDEX IF NOT EXISTS ix_listings_geo ON listings(kanton, gemeinde);
CREATE INDEX IF NOT EXISTS ix_listings_pkey ON listings(property_key);

CREATE TABLE IF NOT EXISTS price_history (
    uid TEXT NOT NULL,
    date TEXT NOT NULL,
    price REAL,
    PRIMARY KEY (uid, date)
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    started TEXT NOT NULL,
    finished TEXT,
    fetched INTEGER, kept INTEGER, new INTEGER, price_changes INTEGER,
    removed INTEGER, reactivated INTEGER,
    complete INTEGER, error TEXT
);

CREATE TABLE IF NOT EXISTS geo_cache (
    key TEXT PRIMARY KEY, kanton TEXT, gemeinde TEXT, bfs INTEGER
);

CREATE TABLE IF NOT EXISTS daily_stats (
    date TEXT NOT NULL, kanton TEXT NOT NULL, gemeinde TEXT NOT NULL,
    offer_type TEXT NOT NULL, category TEXT NOT NULL,
    n_active INTEGER, n_new INTEGER, n_removed INTEGER,
    median_price REAL, median_price_m2 REAL,
    PRIMARY KEY (date, kanton, gemeinde, offer_type, category)
);
"""

UPDATABLE = ["url", "offer_type", "category", "object_type", "title", "rooms", "living_area",
             "floor", "year_built", "year_renovated", "street", "zipcode", "city", "lat", "lon",
             "kanton", "gemeinde", "gemeinde_bfs", "price", "rent_net", "rent_charges",
             "price_per_m2", "published", "agency", "property_key"]


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start_run(conn, source: str) -> int:
    cur = conn.execute("INSERT INTO runs(source, started) VALUES (?, ?)", (source, now_iso()))
    conn.commit()
    return cur.lastrowid


def finish_run(conn, run_id: int, **counts):
    counts["finished"] = now_iso()
    cols = ", ".join(f"{k} = ?" for k in counts)
    conn.execute(f"UPDATE runs SET {cols} WHERE id = ?", (*counts.values(), run_id))
    conn.commit()


def _price_changed(old, new) -> bool:
    if old is None or new is None:
        return old != new
    return abs(old - new) >= 1


def upsert_listings(conn, source: str, listings: list[Listing], today: str,
                    complete: bool, grace_runs: int = 2) -> dict:
    """Schreibt die Inserate eines Quellenlaufs und erkennt neue, geänderte und entfernte."""
    c = {"new": 0, "price_changes": 0, "removed": 0, "reactivated": 0}
    seen: set[str] = set()
    with conn:
        for l in listings:
            if l.uid in seen:
                continue
            seen.add(l.uid)
            row = l.to_row()
            row["property_key"] = property_key(l)
            old = conn.execute("SELECT price, active FROM listings WHERE uid = ?", (l.uid,)).fetchone()
            if old is None:
                cols = ["uid", "source", "source_id", *UPDATABLE, "first_seen", "last_seen"]
                vals = [row.get(k) for k in cols[:-2]] + [today, today]
                conn.execute(f"INSERT INTO listings({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
                conn.execute("INSERT OR REPLACE INTO price_history(uid, date, price) VALUES (?,?,?)",
                             (l.uid, today, l.price))
                c["new"] += 1
                continue
            sets = ", ".join(f"{k} = ?" for k in UPDATABLE)
            conn.execute(
                f"UPDATE listings SET {sets}, last_seen = ?, active = 1, removed_at = NULL, missed_runs = 0 WHERE uid = ?",
                [row.get(k) for k in UPDATABLE] + [today, l.uid])
            if not old["active"]:
                c["reactivated"] += 1
            if _price_changed(old["price"], l.price):
                conn.execute("INSERT OR REPLACE INTO price_history(uid, date, price) VALUES (?,?,?)",
                             (l.uid, today, l.price))
                c["price_changes"] += 1

        if complete:
            # Nur bei vollständigem Lauf: was fehlt, gilt nach `grace_runs` Läufen als entfernt.
            conn.execute(
                "UPDATE listings SET missed_runs = missed_runs + 1 WHERE source = ? AND active = 1 AND last_seen < ?",
                (source, today))
            cur = conn.execute(
                "UPDATE listings SET active = 0, removed_at = ? WHERE source = ? AND active = 1 AND missed_runs >= ?",
                (today, source, grace_runs))
            c["removed"] = cur.rowcount
    return c


def compute_daily_stats(conn, today: str):
    """Aggregiert aktive Inserate pro Gemeinde, Angebotsart und Kategorie."""
    groups: dict[tuple, dict] = {}

    def bucket(k):
        return groups.setdefault(k, {"prices": [], "pm2": [], "n": 0, "new": 0, "removed": 0})

    for r in conn.execute(
            "SELECT kanton, gemeinde, offer_type, category, price, price_per_m2, first_seen, active, removed_at "
            "FROM listings WHERE kanton IS NOT NULL AND (active = 1 OR removed_at = ?)", (today,)):
        for gem in (r["gemeinde"] or "?", "*"):  # "*" = ganzer Kanton
            b = bucket((r["kanton"], gem, r["offer_type"] or "?", r["category"] or "?"))
            if r["active"]:
                b["n"] += 1
                if r["first_seen"] == today:
                    b["new"] += 1
                if r["price"]:
                    b["prices"].append(r["price"])
                if r["price_per_m2"]:
                    b["pm2"].append(r["price_per_m2"])
            elif r["removed_at"] == today:
                b["removed"] += 1
    with conn:
        conn.execute("DELETE FROM daily_stats WHERE date = ?", (today,))
        conn.executemany(
            "INSERT INTO daily_stats VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(today, *k, b["n"], b["new"], b["removed"],
              statistics.median(b["prices"]) if b["prices"] else None,
              round(statistics.median(b["pm2"]), 1) if b["pm2"] else None)
             for k, b in groups.items()])
