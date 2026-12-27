# Les Indés Radios for Music Assistant

A community provider for [Music Assistant](https://music-assistant.io) that plays OÜI FM and other independent French radios of Les Indés Radios, web radios included.

Not affiliated with Les Indés Radios or its stations.

## What it does

- Adds the main program and the web radios of the radios you select to your library, with their logos.
- Shows the title, artist and cover of the song on air, refreshed every 15 seconds while a radio plays.
- Offers the programs in browse and search.

## Setup

Add "Les Indés Radios" under Settings > Music sources and select your radios, listed by the address of their website.
To change the selection later, reconfigure the provider.

## Limits

- The API of the radio websites is undocumented and may change.
- The stations' own stream addresses only work on their websites, so the public ones come from [Radio Browser](https://www.radio-browser.info), matched by name.
  A program without a match is left out: 20 of the 22 OÜI FM programs are found, but only the main program for some radios, and none for a few.
  Adding the missing station to Radio Browser under the name of the program makes it appear within a day or so.

## Requests it sends

- Per selected radio, once a day: one to its website for its programs, one to Radio Browser for their streams.
- While a program plays, every 15 seconds: one to the website of the radio for the song on air.

## Development

`uv sync`, then:

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run codespell
```

`scripts/run.sh` starts a Music Assistant server with the provider on <http://localhost:8095>; it needs ffmpeg 8 or newer.

To test it in Home Assistant before a release, set `provider_repo` to `Rom1-B/ma-indesradios` in the options of the "Music Assistant DEV SERVER" app.
It uses the same ports as the regular app, so stop that one first.

## Licence

Apache-2.0.
