"""Client for the API of Les Indés Radios and for the public stream addresses."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

import aiohttp
from music_assistant_models.errors import (
    InvalidDataError,
    RateLimited,
    ResourceTemporarilyUnavailable,
)

from music_assistant.constants import MASS_USER_AGENT
from music_assistant.helpers.throttle_retry import (
    ThrottlerManager,
    parse_retry_after,
    throttle_with_retries,
)

from .constants import (
    CATALOG_HOST,
    RADIO_BROWSER_LIMIT,
    RADIO_BROWSER_URL,
    REQUEST_TIMEOUT,
    TITLE_INTERVAL_SECONDS,
    TITLE_MAX_AGE_SECONDS,
)
from .helpers import brand_name, latest_song, match_station

_PROGRAM_FIELDS = "id label idMds imageUrl displayOnWebsite"


class IndesRadiosClient:
    """Reads the radios, their programs and the song on air."""

    def __init__(self, session: aiohttp.ClientSession, logger: logging.Logger) -> None:
        """
        Initialize the client.

        :param session: The session to send requests with.
        :param logger: The logger of the provider.
        """
        self.logger = logger
        # neither service names a rate limit, so keep to a polite pace of our own
        self.throttler = ThrottlerManager(
            rate_limit=5, period=5, retry_attempts=2, initial_backoff=2
        )
        self._session = session

    async def get_radios(self) -> list[str]:
        """Return the website host of every radio."""
        data = await self._graphql(CATALOG_HOST, "{ RadiosHosts }")
        return sorted(data["RadiosHosts"], key=lambda host: str(host).removeprefix("www."))

    async def get_programs(self, host: str) -> list[dict[str, Any]]:
        """
        Return the programs of a radio that have a public stream, with its address.

        The addresses the service itself gives only work on its websites, so they come from
        Radio Browser, with one request for all the programs of the radio.

        :param host: The website host of the radio.
        """
        data = await self._graphql(
            host,
            f"{{ Radiostreams {{ {_PROGRAM_FIELDS} }} Webradios {{ {_PROGRAM_FIELDS} }} }}",
        )
        main_programs = data.get("Radiostreams") or []
        programs = [
            program
            for program in main_programs + (data.get("Webradios") or [])
            if program.get("idMds") and program.get("displayOnWebsite") is not False
        ]
        if not programs:
            return []
        labels = [program["label"] for program in programs]
        stations = await self._request(
            "GET",
            RADIO_BROWSER_URL,
            params={
                "name": brand_name([program["label"] for program in main_programs] or labels),
                # other countries have radios of the same name, such as RCA or Latina
                "countrycode": "FR",
                "hidebroken": "true",
                "order": "votes",
                "reverse": "true",
                "limit": str(RADIO_BROWSER_LIMIT),
            },
        )
        return [
            {
                "id": program["id"],
                "name": program["label"],
                "title_id": program["idMds"],
                "image": program.get("imageUrl"),
                "url": station["url_resolved"],
                "codec": station.get("codec") or "",
                "bit_rate": station.get("bitrate") or None,
                "hls": bool(station.get("hls")),
            }
            for program in programs
            if (station := match_station(program["label"], stations, labels))
        ]

    async def get_song(self, host: str, title_id: str) -> dict[str, Any] | None:
        """
        Return the title, artist and coverUrl of the song on air, None between songs.

        :param host: The website host of the radio.
        :param title_id: The id of the program in the title service.
        """
        # The service caches answers by request body, for minutes. The comment asks for a new one
        # per interval, which every listener of the program then shares.
        interval = int(time.time() // TITLE_INTERVAL_SECONDS)
        data = await self._graphql(
            host,
            f"# {interval}\n{{ TitleDiffusions(radioStreamId: {json.dumps(title_id)}, size: 3) "
            "{ timestamp title { title artist coverUrl } } }",
        )
        return latest_song(
            data.get("TitleDiffusions") or [], datetime.now(UTC), TITLE_MAX_AGE_SECONDS
        )

    async def _graphql(self, host: str, query: str) -> dict[str, Any]:
        """
        Send a GraphQL query and return its data.

        :param host: The website host of a radio.
        :param query: The query to send.
        """
        payload = await self._request("POST", f"https://{host}/graphql", json={"query": query})
        if not isinstance(payload, dict) or payload.get("errors") or not payload.get("data"):
            raise InvalidDataError(f"Unexpected answer from {host}")
        data: dict[str, Any] = payload["data"]
        return data

    @throttle_with_retries
    async def _request(self, method: str, url: str, /, **kwargs: Any) -> Any:
        """
        Send a request, at the pace of the throttler, and return the JSON answer.

        :param method: The HTTP method.
        :param url: The address to call.
        :param kwargs: The other arguments of the aiohttp request.
        """
        try:
            async with self._session.request(
                method,
                url,
                headers={"User-Agent": MASS_USER_AGENT},
                timeout=REQUEST_TIMEOUT,
                **kwargs,
            ) as response:
                if response.status == 429:
                    raise RateLimited(
                        f"Rate limited by {response.url.host}",
                        backoff_time=parse_retry_after(response.headers.get("Retry-After")),
                    )
                if response.status >= 500:
                    raise ResourceTemporarilyUnavailable(
                        f"{response.url.host} answered with status {response.status}"
                    )
                if response.status >= 400:
                    raise InvalidDataError(
                        f"{response.url.host} refused the request with status {response.status}"
                    )
                return await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ResourceTemporarilyUnavailable(f"Request to {url} failed: {err}") from err
        except ValueError as err:
            raise InvalidDataError(f"{url} did not answer with JSON") from err
