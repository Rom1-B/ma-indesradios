"""Setup flow of the Les Indés Radios provider: the choice of the radios."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from music_assistant_models.config_entries import ConfigEntry, ConfigValueOption
from music_assistant_models.enums import ConfigEntryType
from music_assistant_models.errors import MusicAssistantError

from music_assistant.models.setup_flow import AbortFlow

from .api import IndesRadiosClient
from .constants import CONF_RADIOS

if TYPE_CHECKING:
    from music_assistant.models.setup_flow import SetupSession


async def run_setup(session: SetupSession) -> None:
    """
    Ask which radios to add.

    :param session: The setup session driving the flow.
    """
    client = IndesRadiosClient(session.mass.http_session, logging.getLogger(__name__))
    try:
        hosts = await client.get_radios()
    except MusicAssistantError as err:
        raise AbortFlow("cannot_connect") from err
    values = await session.form(
        [
            ConfigEntry(
                key=CONF_RADIOS,
                type=ConfigEntryType.STRING,
                required=True,
                multi_value=True,
                options=[
                    ConfigValueOption(host, title=host.removeprefix("www.")) for host in hosts
                ],
                default_value=[],
                value=session.context.setup_data.get(CONF_RADIOS),
            )
        ],
        last_step=True,
    )
    await session.finish({CONF_RADIOS: values[CONF_RADIOS]})
