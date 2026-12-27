"""Pure helpers: program names, stream matching and the song on air."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from datetime import datetime
from itertools import takewhile
from typing import Any

_APOSTROPHE_SUFFIX = re.compile(r"(?<=\w['\u2019])(?:S|T|D|M|Re|Ll|Ve)\b")


def normalize(name: str) -> str:
    """Return a name in lower case ASCII, without accents or punctuation."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", ascii_name))


def brand_name(labels: Sequence[str]) -> str:
    """
    Return the normalized name the main programs of a radio have in common.

    Radios with regional programs have no program named after the radio alone,
    such as "Totem - Lot Nord" and "Totem - Corrèze".

    :param labels: The names of the main programs, at least one.
    """
    names = [normalize(label) for label in labels]
    words = zip(*(name.split() for name in names), strict=False)
    common = " ".join(group[0] for group in takewhile(lambda group: len(set(group)) == 1, words))
    # "radio" alone would match every radio
    return names[0] if common in {"", "radio"} else common


def match_station(
    label: str, stations: Iterable[dict[str, Any]], other_labels: Iterable[str] = ()
) -> dict[str, Any] | None:
    """
    Return the Radio Browser station of a program.

    A station with the same name comes first, then the most voted one that contains the name.

    :param label: The name of the program.
    :param stations: The stations to choose from, as Radio Browser returns them.
    :param other_labels: The names of the other programs, whose stations are never taken.
    """
    wanted = normalize(label)
    others = {normalize(other) for other in other_labels} - {wanted}
    named = [
        (normalize(station.get("name") or ""), station)
        for station in stations
        if station.get("url_resolved") and station.get("lastcheckok")
    ]
    pool = [station for name, station in named if name == wanted] or [
        station
        for name, station in named
        if f" {wanted} " in f" {name} " and not any(_holds(name, o, wanted) for o in others)
    ]
    return max(pool, key=lambda station: station.get("votes") or 0, default=None)


def _holds(name: str, other: str, wanted: str) -> bool:
    """Return whether a station name fits another, more precise program name than the wanted one."""
    return len(other) > len(wanted) and f" {other} " in f" {name} "


def latest_song(
    diffusions: Iterable[dict[str, Any]], now: datetime, max_age: float
) -> dict[str, Any] | None:
    """
    Return the song on air, or None when the last one is over.

    :param diffusions: The last songs, not always sorted by the service.
    :param now: The current time, with a time zone.
    :param max_age: Seconds after its start from which a song is over.
    """
    songs = [d for d in diffusions if d.get("timestamp") and (d.get("title") or {}).get("title")]
    if not songs:
        return None
    latest = max(songs, key=lambda diffusion: str(diffusion["timestamp"]))
    if (now - datetime.fromisoformat(latest["timestamp"])).total_seconds() > max_age:
        return None
    song: dict[str, Any] = latest["title"]
    return song


def artist_case(artist: str) -> str:
    """Return an artist name in title case when the service sends it in capitals."""
    artist = artist.strip()
    if not artist.isupper():
        return artist
    return _APOSTROPHE_SUFFIX.sub(lambda match: match.group().lower(), artist.title())
