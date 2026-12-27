"""Tests of the provider, loaded by a real server; the answers of the services are fixed."""

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest
from music_assistant_models.enums import MediaType, ProviderTier, StreamType
from music_assistant_models.errors import MediaNotFoundError, ResourceTemporarilyUnavailable
from music_assistant_models.media_items import BrowseFolder, Radio

from music_assistant.controllers.streams.constants import STREAMDETAILS_INBAND_TITLE_HANDOFF_KEY
from music_assistant.helpers.util import load_provider_module
from music_assistant.mass import MusicAssistant
from music_assistant.models.music_provider import MusicProvider
from tests import DOMAIN

HOST = "www.ouifm.fr"
MAIN_ID = f"{HOST}:main"


class FakeServices:
    """Answers like the radio websites and Radio Browser, and records the requests."""

    def __init__(self) -> None:
        """Start without recorded requests."""
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.failing = False
        self.songs: list[dict[str, Any]] = []

    async def request(self, _method: str, url: str, **kwargs: Any) -> Any:
        """Stand in for IndesRadiosClient._request."""
        self.calls.append((url, kwargs))
        if self.failing:
            raise ResourceTemporarilyUnavailable("down")
        if "radio-browser" in url:
            return [
                _station("OUI FM", "https://stream/main.mp3", "MP3"),
                _station("Oui FM Reggae", "https://stream/reggae.m3u8", "AAC", hls=1),
            ]
        query = kwargs["json"]["query"]
        if "RadiosHosts" in query:
            return {"data": {"RadiosHosts": ["www.vibration.fr", HOST]}}
        if "TitleDiffusions" in query:
            return {"data": {"TitleDiffusions": self.songs}}
        return {
            "data": {
                "Radiostreams": [_program("main", "Oüi FM")],
                "Webradios": [
                    _program("reggae", "Oüi FM Reggae"),
                    _program("food", "Oüi FM Rock'n'Food"),
                    _program("hidden", "Oüi FM", displayOnWebsite=False),
                ],
            }
        }


def _program(program_id: str, label: str, **values: Any) -> dict[str, Any]:
    return {
        "id": program_id,
        "label": label,
        "idMds": f"mds-{program_id}",
        "imageUrl": f"https://img/{program_id}.jpeg",
        "displayOnWebsite": True,
    } | values


def _station(name: str, url: str, codec: str, hls: int = 0) -> dict[str, Any]:
    return {
        "name": name,
        "url_resolved": url,
        "codec": codec,
        "bitrate": 128,
        "hls": hls,
        "votes": 1,
        "lastcheckok": 1,
    }


@pytest.fixture
async def services(mass: MusicAssistant) -> AsyncGenerator[FakeServices]:
    """Replace the services once the server has started."""
    # the server imports the provider under its own package name
    await load_provider_module(mass.get_provider_manifest(DOMAIN))
    fake = FakeServices()
    with patch(
        f"music_assistant.providers.{DOMAIN}.api.IndesRadiosClient._request",
        fake.request,
    ):
        yield fake


@pytest.fixture
async def provider(mass: MusicAssistant, services: FakeServices) -> MusicProvider:  # noqa: ARG001 - replaces the services
    """Add the provider with one radio, through its setup flow."""
    step = await mass.config.setup_provider(DOMAIN)
    assert [option.value for option in step.entries[0].options] == [HOST, "www.vibration.fr"]
    step = await mass.config.submit_setup_flow(step.flow_id, {"radios": [HOST]})
    assert step.result is not None
    instance = mass.get_provider(step.result["instance_id"])
    assert isinstance(instance, MusicProvider)
    return instance


async def test_provider_is_found(mass: MusicAssistant) -> None:
    """The server finds the provider in this repository as a community provider."""
    assert mass.get_provider_manifest(DOMAIN).tier == ProviderTier.COMMUNITY


async def test_setup_aborts_without_the_list(mass: MusicAssistant, services: FakeServices) -> None:
    """The setup flow says so when the list of radios cannot be loaded."""
    services.failing = True
    step = await mass.config.setup_provider(DOMAIN)
    assert step.reason == "cannot_connect"


async def test_library(provider: MusicProvider) -> None:
    """The programs with a public stream are in the library, with their logo."""
    radios = [radio async for radio in provider.get_library_radios()]
    assert [radio.name for radio in radios] == ["Oüi FM", "Oüi FM Reggae"]
    assert radios[0].item_id == MAIN_ID
    assert radios[0].image is not None
    assert radios[0].image.path == "https://img/main.jpeg"


async def test_programs_are_asked_for_once(provider: MusicProvider, services: FakeServices) -> None:
    """Listing, search and playback share one lookup: one request to each service."""
    _ = [radio async for radio in provider.get_library_radios()]
    # the server writes its cache in the background
    await asyncio.sleep(0.5)
    services.calls.clear()
    await provider.search("reggae", [MediaType.RADIO])
    await provider.get_radio(MAIN_ID)
    await provider.get_stream_details(MAIN_ID, MediaType.RADIO)
    assert services.calls == []


async def test_browse(provider: MusicProvider) -> None:
    """With one radio, its programs are listed right away."""
    items = await provider.browse(f"{provider.instance_id}://")
    assert all(isinstance(item, Radio) for item in items)
    assert len(items) == 2
    with pytest.raises(MediaNotFoundError):
        await provider.browse(f"{provider.instance_id}://www.vibration.fr")


async def test_browse_several_radios(mass: MusicAssistant, provider: MusicProvider) -> None:
    """After a reconfiguration with several radios, each one has a folder with its programs."""
    step = await mass.config.reconfigure_provider(provider.instance_id)
    await mass.config.submit_setup_flow(step.flow_id, {"radios": [HOST, "www.vibration.fr"]})
    reloaded = mass.get_provider(provider.instance_id)
    assert isinstance(reloaded, MusicProvider)
    provider = reloaded
    folders = await provider.browse(f"{provider.instance_id}://")
    assert [folder.name for folder in folders] == ["ouifm.fr", "vibration.fr"]
    assert isinstance(folders[0], BrowseFolder)
    assert len(await provider.browse(folders[0].path)) == 2


async def test_search_ignores_accents(provider: MusicProvider) -> None:
    """A search without accents finds the program."""
    result = await provider.search("oui fm reg", [MediaType.RADIO])
    assert [radio.name for radio in result.radio] == ["Oüi FM Reggae"]
    assert (await provider.search("oui fm", [MediaType.TRACK])).radio == []


async def test_only_selected_hosts_are_called(
    provider: MusicProvider, services: FakeServices
) -> None:
    """An item id with another host is refused without a request."""
    services.calls.clear()
    with pytest.raises(MediaNotFoundError):
        await provider.get_radio("evil.example:main")
    assert services.calls == []


async def test_stream_details(provider: MusicProvider) -> None:
    """A program plays from its public stream, whose own titles are set aside."""
    details = await provider.get_stream_details(MAIN_ID, MediaType.RADIO)
    assert details.path == "https://stream/main.mp3"
    assert details.stream_type == StreamType.HTTP
    assert details.data[STREAMDETAILS_INBAND_TITLE_HANDOFF_KEY] is True
    details = await provider.get_stream_details(f"{HOST}:reggae", MediaType.RADIO)
    assert details.stream_type == StreamType.HLS


async def test_song_on_air(provider: MusicProvider, services: FakeServices) -> None:
    """The song, its artist and its cover are shown, the program between songs."""
    details = await provider.get_stream_details(MAIN_ID, MediaType.RADIO)
    update = details.stream_metadata_update_callback
    assert update is not None

    services.songs = [
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "title": {
                "title": "Creep",
                "artist": "RADIOHEAD",
                "coverUrl": "https://img/c?width=200",
            },
        }
    ]
    await update(details, 0)
    assert details.stream_metadata is not None
    assert details.stream_metadata.title == "Creep"
    assert details.stream_metadata.artist == "Radiohead"
    assert details.stream_metadata.image_url == "https://img/c?width=600"

    services.failing = True
    await update(details, 15)
    assert details.stream_metadata.title == "Creep"

    services.failing = False
    services.songs = []
    await update(details, 30)
    assert details.stream_metadata.title == "Oüi FM"
    assert details.stream_metadata.image_url == "https://img/main.jpeg"
