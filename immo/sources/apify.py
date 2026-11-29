"""Beliebige Apify-Actors als Quelle (z.B. für Homegate, ImmoScout24, Comparis, Newhome).

Apify betreibt fertige Scraper ("Actors") auf eigene Verantwortung des Anbieters und
rechnet nach Verbrauch ab. Pro Actor wird in config.yaml festgelegt, welches Feld
des Actor-Outputs in welches Feld unseres Modells kommt.

Token als Umgebungsvariable APIFY_TOKEN (in GitHub: Repository-Secret).
"""
from __future__ import annotations

import logging
import os
import time
from collections.abc import Iterator

from ..models import Listing, to_float, to_int
from .base import Source

log = logging.getLogger(__name__)

API = "https://api.apify.com/v2"
FLOAT_FIELDS = {"rooms", "living_area", "lat", "lon", "price", "rent_net", "rent_charges"}
INT_FIELDS = {"floor", "year_built", "year_renovated"}


class ApifySource(Source):
    name = "apify"

    def fetch(self) -> Iterator[Listing]:
        token = os.environ.get(self.cfg.get("token_env", "APIFY_TOKEN"))
        if not token:
            self.errors.append("APIFY_TOKEN fehlt")
            log.error("APIFY_TOKEN nicht gesetzt – Apify-Quellen übersprungen")
            return
        auth = {"Authorization": f"Bearer {token}"}
        all_ok = True
        for actor in self.cfg.get("actors", []):
            label = actor["label"]
            try:
                items = self._run_actor(actor, auth)
            except Exception as e:
                all_ok = False
                self.errors.append(f"{label}: {e}")
                log.exception("Apify-Actor %s fehlgeschlagen", label)
                continue
            n = 0
            for item in items:
                l = map_item(item, actor, source=f"apify:{label}")
                if l:
                    n += 1
                    yield l
            log.info("Apify %s: %d Inserate", label, n)
        # Pro Actor eigene Quelle wäre feiner; hier gilt: nur vollständig, wenn alle liefen.
        self.complete = all_ok

    def _run_actor(self, actor: dict, auth: dict) -> list[dict]:
        run = self.http.post_json(f"{API}/acts/{actor['actor']}/runs", json=actor.get("input", {}),
                                  headers=auth)["data"]
        deadline = time.monotonic() + int(actor.get("timeout_min", 30)) * 60
        while run["status"] in ("READY", "RUNNING"):
            if time.monotonic() > deadline:
                raise TimeoutError("Actor-Lauf dauert zu lange")
            time.sleep(15)
            run = self.http.get_json(f"{API}/actor-runs/{run['id']}", headers=auth)["data"]
        if run["status"] != "SUCCEEDED":
            raise RuntimeError(f"Actor-Status {run['status']}")
        items: list[dict] = []
        offset, limit = 0, 1000
        while True:
            page = self.http.get_json(f"{API}/datasets/{run['defaultDatasetId']}/items",
                                      params={"format": "json", "clean": "true", "offset": offset, "limit": limit},
                                      headers=auth)
            items.extend(page)
            if len(page) < limit:
                return items
            offset += limit


def get_path(obj, path: str):
    for part in path.split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def map_item(item: dict, actor: dict, source: str) -> Listing | None:
    mapping: dict = actor.get("map", {})
    values: dict = dict(actor.get("constants", {}))
    for field, paths in mapping.items():
        for p in ([paths] if isinstance(paths, str) else paths):
            v = get_path(item, p)
            if v not in (None, ""):
                values[field] = v
                break
    for field, table in actor.get("value_map", {}).items():  # z.B. offer_type: {rent: RENT}
        if field in values:
            values[field] = table.get(str(values[field]).lower(), values[field])
    sid = values.pop("source_id", None)
    if sid is None:
        return None
    for f in FLOAT_FIELDS & values.keys():
        values[f] = to_float(values[f])
    for f in INT_FIELDS & values.keys():
        values[f] = to_int(values[f])
    if "zipcode" in values:
        values["zipcode"] = str(values["zipcode"]).split(".")[0]
    allowed = Listing.__dataclass_fields__.keys() - {"source", "source_id"}
    return Listing(source=source, source_id=str(sid), **{k: v for k, v in values.items() if k in allowed})
