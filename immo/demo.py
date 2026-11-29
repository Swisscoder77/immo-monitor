"""Erzeugt eine Beispiel-Datenbank mit erfundenen Inseraten über 120 Tage.

Nur zum Ausprobieren der Karte ohne Netzzugang. Die Werte sind zufällig und
grob an das Preisniveau angelehnt – keine echten Marktdaten.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

from . import db
from .models import Listing

# (Gemeinde, Kanton, BFS, PLZ, lat, lon, Kaufpreis CHF/m², Miete CHF/m²/Jahr)
PLACES = [
    ("Zug", "ZG", 1711, "6300", 47.166, 8.516, 19300, 520),
    ("Baar", "ZG", 1701, "6340", 47.196, 8.529, 15800, 480),
    ("Cham", "ZG", 1702, "6330", 47.182, 8.463, 15600, 450),
    ("Steinhausen", "ZG", 1708, "6312", 47.195, 8.486, 15100, 440),
    ("Risch", "ZG", 1707, "6343", 47.141, 8.431, 15700, 430),
    ("Zürich", "ZH", 261, "8004", 47.377, 8.527, 21000, 560),
    ("Winterthur", "ZH", 230, "8400", 47.500, 8.724, 11500, 330),
    ("Uster", "ZH", 198, "8610", 47.347, 8.721, 13000, 360),
    ("Horgen", "ZH", 133, "8810", 47.259, 8.598, 15500, 420),
    ("Küsnacht (ZH)", "ZH", 154, "8700", 47.318, 8.583, 22000, 560),
    ("Dübendorf", "ZH", 191, "8600", 47.397, 8.618, 13500, 380),
]


def build(db_path: str, days: int = 120, n_per_place: int = 40, seed: int = 7):
    rnd = random.Random(seed)
    conn = db.connect(db_path)
    start = date.today() - timedelta(days=days)
    pool: list[Listing] = []
    next_id = 1

    def new_listing(place):
        nonlocal next_id
        gem, kt, bfs, plz, lat, lon, buy, rent = place
        offer = "RENT" if rnd.random() < 0.65 else "SALE"
        cat = "APARTMENT" if rnd.random() < 0.8 else "HOUSE"
        rooms = rnd.choice([1.5, 2.5, 3.5, 3.5, 4.5, 4.5, 5.5, 6.5])
        area = round(rooms * rnd.uniform(24, 32))
        f = rnd.lognormvariate(0, 0.15)
        price = round(area * rent * f / 12, -1) if offer == "RENT" else round(area * buy * f, -4)
        next_id += 1
        src = "flatfox" if rnd.random() < 0.7 else "csv:demo"
        return Listing(
            source=src, source_id=str(next_id), url=None, offer_type=offer, category=cat,
            title=f"{rooms:g}-Zimmer-{'Wohnung' if cat == 'APARTMENT' else 'Haus'} (Demo)",
            rooms=rooms, living_area=area, zipcode=plz, city=gem,
            lat=lat + rnd.gauss(0, 0.008), lon=lon + rnd.gauss(0, 0.011), price=price,
            kanton=kt, gemeinde=gem, gemeinde_bfs=bfs, year_built=rnd.randint(1960, 2025))

    for place in PLACES:
        for _ in range(n_per_place):
            pool.append(new_listing(place))

    for d in range(days + 1):
        today = (start + timedelta(days=d)).isoformat()
        # Abgänge, Preisänderungen, neue Inserate
        pool = [l for l in pool if rnd.random() > 0.025]
        for l in pool:
            if rnd.random() < 0.01:
                l.price = round(l.price * rnd.uniform(0.92, 0.99), -1)
        for place in PLACES:
            for _ in range(rnd.choice([0, 0, 1, 1, 2])):
                pool.append(new_listing(place))
        for src in {l.source for l in pool}:
            db.upsert_listings(conn, src, [l for l in pool if l.source == src], today, complete=True, grace_runs=1)
        db.compute_daily_stats(conn, today)
    conn.close()
