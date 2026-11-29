"""Basisklasse für Datenquellen. Neue Quelle = neue Klasse + Eintrag in config.yaml."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator

from ..models import Listing


class Source(ABC):
    #: Kurzname, wird Teil der Inserat-ID (z.B. "flatfox:12345")
    name: str = "base"

    def __init__(self, cfg: dict, regions: list[dict], http):
        self.cfg = cfg or {}
        self.regions = regions
        self.http = http
        #: True, wenn der Lauf alle Inserate der Regionen gesehen hat.
        #: Nur dann werden fehlende Inserate als entfernt markiert.
        self.complete = False
        self.errors: list[str] = []

    @abstractmethod
    def fetch(self) -> Iterator[Listing]:
        """Liefert alle aktuell sichtbaren Inserate der konfigurierten Regionen."""
