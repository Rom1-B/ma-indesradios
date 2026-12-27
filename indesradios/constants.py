"""Constants for the Les Indés Radios provider."""

from __future__ import annotations

from typing import Final

import aiohttp

CONF_RADIOS: Final = "radios"

# every radio website serves the same GraphQL schema, this one is asked for the list of radios
CATALOG_HOST: Final = "www.ouifm.fr"
RADIO_BROWSER_URL: Final = "https://all.api.radio-browser.info/json/stations/search"
RADIO_BROWSER_LIMIT: Final = 300

REQUEST_TIMEOUT: Final = aiohttp.ClientTimeout(total=15)
PROGRAMS_CACHE_SECONDS: Final = 24 * 3600
TITLE_INTERVAL_SECONDS: Final = 15
# past this age the last song is over: the radio airs a show, news or ads
TITLE_MAX_AGE_SECONDS: Final = 15 * 60
