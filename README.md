# Immo-Monitor Zug & Zürich

Erfasst jeden Tag automatisch Immobilieninserate in den Kantonen Zug und Zürich, speichert Preise und Preisänderungen und zeigt alles auf einer interaktiven Karte.

- **Täglich per GitHub Actions**, ohne eigenen Server
- **Mehrere Datenquellen kombinierbar:** Flatfox ist eingebaut, weitere Portale über Apify-Actors, eigene Objekte per CSV
- **Exakte Zuordnung** zu Gemeinde und Kanton über die Gemeindegrenzen von swisstopo
- **Verlauf:** Preisänderungen, neue und entfernte Inserate, Tage bis zum Verschwinden
- **Duplikate:** dasselbe Objekt auf mehreren Portalen wird erkannt
- **Karte** (MapLibre + OpenFreeMap) mit Filtern, Preisverlauf pro Inserat und Statistik pro Gemeinde
  - Farbe = Preisklasse (5 Stufen) innerhalb der Objektart, getrennt nach Miete und Kauf: Wohnung/Haus/Gewerbe nach CHF/m², Zimmer/Parkplatz/Bauland nach Preis
  - Objektarten einzeln ein-/ausblendbar (Standard: Wohnung + Haus)
  - entfernte Inserate als blasser Ring, wählbar für die letzten 7 Tage bis 2 Jahre; neue (7 Tage) mit dunklem Rand
- **Kosten:** 0 CHF mit öffentlichem Repository (Apify optional, nach Verbrauch)

```
 Flatfox-API ─┐
 Apify-Actors ┼─► immo run ─► geo.admin.ch ─► SQLite ─► immo export ─► web/data/*.json ─► GitHub Pages
 CSV-Dateien ─┘   (täglich)   (Gemeinde)       (Branch "data")
```

## Schnellstart lokal

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Ohne Netz ausprobieren: Beispieldaten erzeugen und Karte öffnen
python -m immo --db demo.sqlite demo
python -m immo --db demo.sqlite export --out web/data
python -m http.server -d web 8000        # → http://localhost:8000

# Echte Daten
python -m immo run                       # alle aktiven Quellen aus config.yaml
python -m immo export                    # Karte aktualisieren
python -m immo info                      # Überblick
python -m pytest -q                      # Tests
```

Der erste echte Lauf dauert länger, weil jede Lage einmal bei geo.admin.ch nachgeschlagen wird. Danach kommen diese Werte aus dem Cache.

## Auf GitHub einrichten

1. Neues Repository anlegen und diesen Ordner pushen.
2. In `config.yaml` bei `user_agent` deine Kontaktadresse eintragen.
3. **Settings → Pages → Source: GitHub Actions** wählen.
4. **Actions → «Täglich Inserate erfassen» → Run workflow** einmal von Hand starten.
5. Danach läuft der Job jeden Morgen. Die Karte liegt unter `https://<benutzer>.github.io/<repo>/`.

Die Datenbank liegt gezippt auf dem Branch `data`. Dieser Branch wird bei jedem Lauf überschrieben und hat immer nur einen Commit, damit das Repository nicht wächst. Die Historie steckt in der Datenbank selbst. Zusätzlich wird jeder Lauf 14 Tage lang als Artefakt gesichert.

**Wichtig zu den Gratis-Limits:**
- GitHub Pages ist bei **privaten** Repositories nur mit einem Bezahlplan verfügbar. Alternativ kannst du das Repository öffentlich machen oder den Ordner `web/` gratis über Cloudflare Pages oder Netlify ausliefern.
- Actions ist für öffentliche Repositories gratis. Bei privaten Repositories sind 2000 Minuten pro Monat inklusive, ein Lauf braucht nur wenige Minuten.
- GitHub pausiert geplante Workflows, wenn ein Repository 60 Tage lang keine Aktivität hat. In diesem Fall den Workflow unter Actions wieder aktivieren oder ab und zu einen Commit machen.

## Datenquellen

| Quelle | Status | Zugriff |
|---|---|---|
| **Flatfox** | eingebaut, aktiv | öffentliche JSON-API (`/api/v1/pin/`, `/api/v1/public-listing/`) |
| **Apify-Actors** (z.B. Homegate, ImmoScout24, Comparis, Newhome) | vorbereitet, `enabled: false` | Apify-API, Token als Secret `APIFY_TOKEN` |
| **CSV** | vorbereitet | eigene Objekte oder Exporte, siehe `data/eigene_objekte.example.csv` |

**So aktivierst du Apify:**
1. Konto bei apify.com anlegen und im Store einen Actor für das gewünschte Portal wählen.
2. Den Actor einmal manuell laufen lassen und den Output ansehen.
3. In `config.yaml` unter `apify.actors` die Actor-ID, das Input und das Feld-Mapping (`map`) an diesen Output anpassen. Pro Portal ist ein Eintrag möglich.
4. Den Token als Repository-Secret `APIFY_TOKEN` hinterlegen und `enabled: true` setzen.

**Rechtliches:** Die Flatfox-API ist öffentlich, aber nicht offiziell dokumentiert, und kann sich ändern. Homegate und ImmoScout24 (SMG) bieten keine offene API an. Prüfe vor dem Einsatz die Nutzungsbedingungen der Portale. Das gilt auch, wenn ein Drittanbieter wie Apify die Daten holt, und besonders, wenn du die Daten weitergibst oder kommerziell nutzt. Der Collector arbeitet absichtlich langsam (`min_interval`) und gibt sich mit einem User-Agent zu erkennen.

## Eigene Quelle hinzufügen

```python
# immo/sources/meine_quelle.py
from .base import Source
from ..models import Listing

class MeineQuelle(Source):
    name = "meine"
    def fetch(self):
        for item in self.http.get_json("https://…", params={…}):
            yield Listing(source=self.name, source_id=str(item["id"]), price=…, lat=…, lon=…)
        self.complete = True   # nur wenn wirklich alles gelesen wurde
```

Danach die Klasse in `immo/sources/__init__.py` in die `REGISTRY` eintragen und in `config.yaml` unter `sources: meine: {enabled: true}` aktivieren.

## Datenmodell (SQLite)

| Tabelle | Inhalt |
|---|---|
| `listings` | ein Eintrag pro Inserat mit aktuellem Stand und den Spalten `first_seen`, `last_seen`, `removed_at`, `active` und `property_key` (für Duplikate) |
| `price_history` | eine Zeile pro Preisänderung |
| `daily_stats` | pro Tag, Gemeinde (`*` = ganzer Kanton), Angebot und Objektart: Anzahl, neue, entfernte, Median-Preis und Median-Preis pro m² |
| `runs` | Protokoll jedes Laufs |
| `geo_cache` | Zuordnung von Koordinaten zu Gemeinden (ca. 100-m-Raster) |

**Preise:** Bei Miete steht in `price` die Bruttomiete pro Monat, bei Kauf der Kaufpreis. `price_per_m2` ist bei Miete in CHF pro m² und Jahr angegeben (wie auf dem Schweizer Markt üblich), bei Kauf in CHF pro m².

**Entfernt:** Ein Inserat gilt als entfernt, wenn es in `removal_grace_runs` aufeinanderfolgenden *vollständigen* Läufen fehlt. Bei einem unvollständigen Lauf, etwa wegen eines API-Fehlers, wird nichts entfernt.

Beispielabfragen:

```sql
-- Preissenkungen der letzten 7 Tage in Baar
SELECT l.title, l.price, l.url FROM listings l
JOIN price_history h USING(uid)
WHERE l.gemeinde = 'Baar' AND h.date >= date('now','-7 day') AND l.active = 1;

-- Median CHF/m² Mietwohnungen pro Gemeinde, heute
SELECT gemeinde, n_active, median_price_m2 FROM daily_stats
WHERE date = (SELECT MAX(date) FROM daily_stats) AND offer_type='RENT' AND category='APARTMENT'
ORDER BY median_price_m2 DESC;
```

## Skalierung

SQLite kommt problemlos mit Millionen von Zeilen zurecht. Da nur Änderungen gespeichert werden, bleibt die Datei für zwei Kantone auch nach Jahren klein (gezippt deutlich unter dem 100-MB-Limit von GitHub). Wird es trotzdem zu gross, gibt es zwei nächste Schritte:
- `db.py` auf PostgreSQL umstellen, zum Beispiel mit den Gratis-Stufen von Neon oder Supabase. Die SQL-Abfragen sind fast identisch.
- Die Exporte für die Karte nach Kanton oder Monat aufteilen.

## Bekannte Grenzen

- **Abdeckung:** Flatfox allein deckt nur einen Teil des Markts ab. Homegate und ImmoScout24 haben zusammen den grössten Anteil und lassen sich nur über Apify oder andere Drittanbieter anbinden.
- **Angebotspreise:** Erfasst werden die inserierten Preise, nicht die effektiven Abschlusspreise.
- **Duplikate:** Die Erkennung ist eine Heuristik. Sie vergleicht PLZ, Zimmerzahl, Fläche auf ±1,5 m² und Preis auf ±5 %, und zwar nur zwischen verschiedenen Portalen.
- **Gemeindegrenzen:** Durch das 100-m-Raster des Caches kann ein Inserat direkt an einer Gemeindegrenze der Nachbargemeinde zugeordnet werden.
