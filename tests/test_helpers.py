"""Tests of the pure helpers."""

from datetime import UTC, datetime
from typing import Any

import pytest

from indesradios.helpers import artist_case, brand_name, latest_song, match_station, normalize

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)


def _station(name: str, votes: int = 1, **values: Any) -> dict[str, Any]:
    return {"name": name, "votes": votes, "url_resolved": f"http://x/{name}", "lastcheckok": 1} | (
        values
    )


def _song(title: str, timestamp: str) -> dict[str, Any]:
    return {"timestamp": timestamp, "title": {"title": title, "artist": "A", "coverUrl": None}}


def test_normalize() -> None:
    """Accents, case and punctuation do not count."""
    assert normalize("Oüi FM Rock'n'Food!") == "oui fm rock n food"


@pytest.mark.parametrize(
    ("labels", "brand"),
    [
        (["Oüi FM"], "oui fm"),
        (["Totem - Lot Nord", "Totem - Corrèze"], "totem"),
        (["Radio Bleue", "Radio Verte"], "radio bleue"),
        (["K6FM Dijon", "Tran6stor"], "k6fm dijon"),
    ],
)
def test_brand_name(labels: list[str], brand: str) -> None:
    """The brand is what the main programs have in common, never a word every radio has."""
    assert brand_name(labels) == brand


def test_match_prefers_the_exact_name() -> None:
    """The station of the same name wins over a more voted one that contains it."""
    stations = [_station("OUI FM Rock Inde", 90), _station("Ouï FM", 2), _station("OUI FM", 5)]
    match = match_station("Oüi FM", stations)
    assert match is not None
    assert match["name"] == "OUI FM"


def test_match_falls_back_to_a_longer_name() -> None:
    """Without the same name, the most voted station that holds the name as whole words wins."""
    stations = [_station("Vibration Tours HD", 1), _station("Vibration Tours 64k", 3)]
    match = match_station("Vibration Tours", stations)
    assert match is not None
    assert match["name"] == "Vibration Tours 64k"
    assert match_station("RCA", [_station("Orcaradio")]) is None


def test_match_leaves_the_station_of_another_program() -> None:
    """A program never gets the station of a more precise one."""
    stations = [_station("Latina Reggaeton")]
    labels = ["Latina", "Latina Reggaeton"]
    assert match_station("Latina", stations, labels) is None
    assert match_station("Latina Reggaeton", stations, labels) is not None


def test_match_skips_broken_stations() -> None:
    """A station without address or that failed its last check is not used."""
    stations = [_station("Oui FM", lastcheckok=0), _station("Oui FM", url_resolved="")]
    assert match_station("Oüi FM", stations) is None


def test_latest_song() -> None:
    """The latest song counts, whatever the order, until it is over."""
    songs = [_song("old", "2026-12-27T11:50:00Z"), _song("new", "2026-12-27T11:58:00Z")]
    song = latest_song(songs, NOW, 900)
    assert song is not None
    assert song["title"] == "new"
    assert latest_song(songs, NOW, 60) is None
    assert latest_song([], NOW, 900) is None


@pytest.mark.parametrize(
    ("sent", "shown"),
    [
        ("DESTINY'S CHILD", "Destiny's Child"),
        ("AC/DC", "Ac/Dc"),
        ("PJ Harvey", "PJ Harvey"),
        ("", ""),
    ],
)
def test_artist_case(sent: str, shown: str) -> None:
    """Only a name in capitals changes, and the letter after an apostrophe stays small."""
    assert artist_case(sent) == shown
