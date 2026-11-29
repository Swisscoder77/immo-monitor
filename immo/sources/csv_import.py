"""CSV-Dateien als Quelle – für eigene Objekte, Exporte oder manuell erfasste Inserate.

Spaltennamen entsprechen den Feldern in `immo.models.Listing` (mindestens `source_id`).
"""
from __future__ import annotations

import csv
from collections.abc import Iterator
from pathlib import Path

from .apify import map_item
from .base import Source


class CsvSource(Source):
    name = "csv"

    def fetch(self) -> Iterator:
        ok = True
        for f in self.cfg.get("files", []):
            path, label = Path(f["path"]), f["label"]
            if not path.exists():
                ok = False
                self.errors.append(f"{path} fehlt")
                continue
            with path.open(newline="", encoding="utf-8-sig") as fh:
                reader = csv.DictReader(fh, delimiter=f.get("delimiter", ","))
                spec = {"map": {c: c for c in (reader.fieldnames or [])}, "constants": f.get("constants", {})}
                for row in reader:
                    l = map_item(row, spec, source=f"csv:{label}")
                    if l:
                        yield l
        self.complete = ok
