import json
from functools import lru_cache
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from services.rules import RuleError


def search(query):
    query = " ".join(query.split())
    if not 2 <= len(query) <= 100:
        raise RuleError("Enter 2 to 100 characters for a scientific name.")
    return _lookup(query.casefold(), int(monotonic()) // 900)


@lru_cache(maxsize=128)
def _lookup(query, cache_window):
    params = urlencode(dict(q=query, rank="SPECIES", kingdom="Plantae", limit=8))
    request = Request("https://api.gbif.org/v1/species/search?" + params,
                      headers={"Accept": "application/json", "User-Agent": "ELEC4-CS26/1.0"})
    try:
        with urlopen(request, timeout=5) as response:
            payload = json.load(response)
        results = payload["results"]
        if not isinstance(results, list):
            raise TypeError("results")
        return [{"gbif_id": record["key"], "scientific_name": record["scientificName"],
                 "status": record.get("taxonomicStatus") or ""} for record in results
                if isinstance(record, dict) and type(record.get("key")) is int
                and isinstance(record.get("scientificName"), str)]
    except HTTPError as exc:
        exc.close()
        message = "GBIF is limiting requests. Try again shortly." if exc.code == 429 else "GBIF is unavailable."
    except (URLError, TimeoutError, OSError):
        message = "GBIF could not be reached. Check your connection or try again."
    except (ValueError, KeyError, TypeError, AttributeError):
        message = "GBIF returned an unexpected response."
    raise RuleError(f"{message} You can enter the species manually.", 503)
