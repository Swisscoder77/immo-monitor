"""Kommandozeile.

    python -m immo run      # alle aktiven Quellen abfragen und speichern
    python -m immo export   # Dateien für die Karte schreiben (web/data)
    python -m immo info     # Kurzüberblick über die Datenbank
    python -m immo demo     # Beispiel-Datenbank zum Ausprobieren
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys

import yaml

from . import demo, export, pipeline


def main(argv=None):
    ap = argparse.ArgumentParser(prog="immo")
    ap.add_argument("--db", default="immo.sqlite")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="Quellen abfragen")
    r.add_argument("--config", default="config.yaml")
    r.add_argument("--only", nargs="*", help="nur diese Quellen, z.B. flatfox")

    e = sub.add_parser("export", help="Karten-Daten schreiben")
    e.add_argument("--out", default="web/data")
    e.add_argument("--removed-days", type=int, default=730, help="entfernte Inserate so lange zeigen")

    sub.add_parser("info", help="Überblick")

    d = sub.add_parser("demo", help="Beispiel-Datenbank erzeugen")
    d.add_argument("--days", type=int, default=120)

    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if a.cmd == "run":
        with open(a.config, encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh)
        summary = pipeline.run(cfg, a.db, only=a.only)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        # Exit-Code 1, wenn keine Quelle vollständig lief -> GitHub zeigt den Lauf rot
        return 0 if any(s["complete"] for s in summary) else 1
    if a.cmd == "export":
        print(json.dumps(export.export(a.db, a.out, a.removed_days, demo=_is_demo(a.db)), ensure_ascii=False))
        return 0
    if a.cmd == "info":
        conn = sqlite3.connect(a.db)
        for q in ("SELECT kanton, offer_type, COUNT(*) FROM listings WHERE active=1 GROUP BY 1,2",
                  "SELECT source, COUNT(*) FROM listings GROUP BY 1",
                  "SELECT source, started, fetched, kept, new, removed, complete FROM runs ORDER BY id DESC LIMIT 5"):
            for row in conn.execute(q):
                print(*row, sep="\t")
            print()
        return 0
    if a.cmd == "demo":
        demo.build(a.db, days=a.days)
        conn = sqlite3.connect(a.db)
        conn.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('demo','1')")
        conn.commit()
        print(f"Demo-Datenbank geschrieben: {a.db}")
        return 0
    return 2


def _is_demo(path: str) -> bool:
    try:
        conn = sqlite3.connect(path)
        return bool(conn.execute("SELECT v FROM meta WHERE k='demo'").fetchone())
    except sqlite3.Error:
        return False


if __name__ == "__main__":
    sys.exit(main())
