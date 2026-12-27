"""The Les Indés Radios music provider."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from typing import Any

from music_assistant_models.enums import ContentType, ImageType, MediaType, StreamType
from music_assistant_models.errors import MediaNotFoundError, MusicAssistantError
from music_assistant_models.media_items import (
    AudioFormat,
    BrowseFolder,
    ItemMapping,
    MediaItemImage,
    MediaItemType,
    ProviderMapping,
    Radio,
    SearchResults,
)
from music_assistant_models.streamdetails import StreamDetails, StreamMetadata

from music_assistant.controllers.cache import use_cache
from music_assistant.controllers.streams.constants import STREAMDETAILS_INBAND_TITLE_HANDOFF_KEY
from music_assistant.models.music_provider import MusicProvider

from .api import IndesRadiosClient
from .constants import CONF_RADIOS, PROGRAMS_CACHE_SECONDS, TITLE_INTERVAL_SECONDS
from .helpers import artist_case, normalize


class IndesRadiosProvider(MusicProvider):
    """The programs of the selected radios; an item id is `<website host>:<program id>`."""

    _client: IndesRadiosClient

    @property
    def is_streaming_provider(self) -> bool:
        """Return True: the radios are streamed from the internet."""
        return True

    @property
    def max_concurrent_streams(self) -> None:
        """Return None: the public streams have no limit per listener."""
        return None

    async def handle_async_init(self) -> None:
        """Create the client; no request is sent until something is asked for."""
        self._client = IndesRadiosClient(self.mass.http_session, self.logger)

    async def get_library_radios(self) -> AsyncGenerator[Radio]:
        """Return every program of the selected radios."""
        for host in self._hosts:
            try:
                programs = await self._get_programs(host)
            except MusicAssistantError as err:
                # keeps the programs of this radio in the library until it answers again
                self.report_skipped_sync_item(MediaType.RADIO, None, err)
                continue
            for program in programs:
                yield self._parse_radio(host, program)

    async def get_radio(self, prov_radio_id: str) -> Radio:
        """Return the program with the given id."""
        return self._parse_radio(*await self._get_program(prov_radio_id))

    async def search(
        self, search_query: str, media_types: list[MediaType], limit: int = 5
    ) -> SearchResults:
        """
        Return the programs of the selected radios whose name contains the search query.

        :param search_query: The text to search for.
        :param media_types: The media types to include.
        :param limit: The maximum number of items per media type.
        """
        result = SearchResults()
        query = normalize(search_query)
        if MediaType.RADIO not in media_types or not query:
            return result
        found: list[Radio] = []
        for host in self._hosts:
            try:
                programs = await self._get_programs(host)
            except MusicAssistantError as err:
                self.logger.debug("Search skips %s: %s", host, err)
                continue
            found.extend(
                self._parse_radio(host, program)
                for program in programs
                if query in normalize(program["name"])
            )
        result.radio = found[:limit]
        return result

    async def browse(self, path: str) -> Sequence[MediaItemType | ItemMapping | BrowseFolder]:
        """
        Return a folder per selected radio, or the programs of one.

        :param path: The path to browse, `<instance id>://<website host>`.
        """
        host = path.partition("://")[2].strip("/")
        hosts = self._hosts
        if not host and len(hosts) == 1:
            host = hosts[0]
        if not host:
            return [
                BrowseFolder(
                    item_id=item,
                    provider=self.instance_id,
                    path=f"{self.instance_id}://{item}",
                    name=item.removeprefix("www."),
                )
                for item in hosts
            ]
        if host not in hosts:
            raise MediaNotFoundError(f"Radio {host} is not selected")
        return [self._parse_radio(host, program) for program in await self._get_programs(host)]

    async def get_stream_details(self, item_id: str, media_type: MediaType) -> StreamDetails:
        """Return how the server gets the audio of a program."""
        if media_type != MediaType.RADIO:
            raise MediaNotFoundError(f"Unsupported media type: {media_type}")
        _, program = await self._get_program(item_id)
        return StreamDetails(
            provider=self.instance_id,
            item_id=item_id,
            audio_format=AudioFormat(
                content_type=ContentType.try_parse(program["codec"]),
                bit_rate=program["bit_rate"],
            ),
            media_type=MediaType.RADIO,
            stream_type=StreamType.HLS if program["hls"] else StreamType.HTTP,
            path=program["url"],
            allow_seek=False,
            can_seek=False,
            stream_metadata_update_callback=self._update_stream_metadata,
            stream_metadata_update_interval=TITLE_INTERVAL_SECONDS,
            # the streams carry a fixed placeholder as title: keep it from replacing the song
            data={STREAMDETAILS_INBAND_TITLE_HANDOFF_KEY: True},
        )

    async def _update_stream_metadata(self, streamdetails: StreamDetails, elapsed: int) -> None:
        """
        Set the song on air on a stream that plays.

        :param streamdetails: The stream to update.
        :param elapsed: Seconds the stream has played.
        """
        try:
            host, program = await self._get_program(streamdetails.item_id)
            song = await self._client.get_song(host, program["title_id"])
        except MusicAssistantError as err:
            self.logger.debug("No title for %s: %s", streamdetails.item_id, err)
            return
        if song is None:
            streamdetails.stream_metadata = StreamMetadata(
                title=program["name"], image_url=program["image"]
            )
            return
        cover = song.get("coverUrl")
        streamdetails.stream_metadata = StreamMetadata(
            title=song["title"].strip(),
            artist=artist_case(song.get("artist") or "") or None,
            # covers come 200 pixels wide, the image service serves any width
            image_url=cover.replace("width=200", "width=600") if cover else program["image"],
        )

    @property
    def _hosts(self) -> list[str]:
        """Return the website hosts of the selected radios."""
        value = self.get_setup_value(CONF_RADIOS)
        return [str(host) for host in value] if isinstance(value, list) else []

    @use_cache(PROGRAMS_CACHE_SECONDS, allow_expired_cache=True)
    async def _get_programs(self, host: str) -> list[dict[str, Any]]:
        """Return the programs of a radio, asked for once a day."""
        return await self._client.get_programs(host)

    async def _get_program(self, item_id: str) -> tuple[str, dict[str, Any]]:
        """Return the website host and the program an item id stands for."""
        host, _, program_id = item_id.partition(":")
        # an item id comes from outside: only ever call the hosts the user selected
        if host in self._hosts:
            for program in await self._get_programs(host):
                if program["id"] == program_id:
                    return host, program
        raise MediaNotFoundError(f"Radio {item_id} not found")

    def _parse_radio(self, host: str, program: dict[str, Any]) -> Radio:
        """Return the media item of a program."""
        item_id = f"{host}:{program['id']}"
        radio = Radio(
            item_id=item_id,
            provider=self.instance_id,
            name=program["name"],
            provider_mappings={
                ProviderMapping(
                    item_id=item_id,
                    provider_domain=self.domain,
                    provider_instance=self.instance_id,
                )
            },
        )
        if program["image"]:
            radio.metadata.add_image(
                MediaItemImage(
                    type=ImageType.THUMB,
                    path=program["image"],
                    provider=self.instance_id,
                    remotely_accessible=True,
                )
            )
        return radio
