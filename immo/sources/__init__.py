"""Registry aller Datenquellen. Eigene Quelle: Klasse von `Source` ableiten und hier eintragen."""
from .apify import ApifySource
from .base import Source
from .csv_import import CsvSource
from .flatfox import FlatfoxSource

REGISTRY: dict[str, type[Source]] = {
    "flatfox": FlatfoxSource,
    "apify": ApifySource,
    "csv": CsvSource,
}

__all__ = ["REGISTRY", "Source"]
