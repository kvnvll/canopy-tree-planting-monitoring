import json
import math
from functools import lru_cache
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from services.rules import RuleError

_request_lock = Lock()
_next_request_time = 0.0


def search(query):
    query = " ".join(query.split())
    if not 2 <= len(query) <= 100:
        raise RuleError("Enter 2 to 100 characters for a place name.")
    return _lookup(query.casefold(), int(monotonic()) // 900)


def _wait_for_request_slot():
    global _next_request_time
    with _request_lock:
        delay = _next_request_time - monotonic()
        if delay > 0:
            sleep(delay)
        _next_request_time = monotonic() + 1


@lru_cache(maxsize=128)
def _lookup(query, cache_window):
    params = urlencode({
        "format": "jsonv2", "limit": 8, "countrycodes": "ph", "bounded": 1,
        "viewbox": "119.5,16.6,121.2,15.6", "q": query,
    })
    remote = Request(
        "https://nominatim.openstreetmap.org/search?" + params,
        headers={
            "Accept": "application/json",
            "User-Agent": "CanopyTreePlantingMonitoring/1.0 (+https://github.com/kvnvll/canopy-tree-planting-monitoring)",
        },
    )
    _wait_for_request_slot()
    try:
        with urlopen(remote, timeout=8) as response:
            payload = json.load(response)
        if not isinstance(payload, list):
            raise TypeError("results")
        results = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            try:
                latitude, longitude = float(item["lat"]), float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if (math.isfinite(latitude) and math.isfinite(longitude)
                    and 15.6 <= latitude <= 16.6 and 119.5 <= longitude <= 121.2):
                results.append({"lat": latitude, "lon": longitude})
        return results
    except HTTPError as exc:
        exc.close()
        message = ("Location search is being rate limited. Try again shortly."
                   if exc.code == 429 else "Location search is temporarily unavailable.")
    except (URLError, TimeoutError, OSError):
        message = "Location search could not be reached. Check your connection or try again."
    except (ValueError, KeyError, TypeError, AttributeError):
        message = "Location search returned an unexpected response."
    raise RuleError(message, 503)
