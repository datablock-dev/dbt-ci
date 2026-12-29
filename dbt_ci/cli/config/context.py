"""Say which config file settings a run uses, and which it leaves out."""

import logging
from dataclasses import dataclass

import click

from .parser import config_event, config_provenance, settings_layers

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Layer:
    """A part of the config file: the top level, a profile, or an `on:` block of either."""

    profile: str | None = None
    event: str | None = None

    @property
    def label(self) -> str:
        """How messages name the layer, e.g. "'on: push' in profile 'prod'"."""
        event = f"'on: {self.event}'" if self.event else ""
        profile = f"profile '{self.profile}'" if self.profile else ""
        return " in ".join(part for part in (event, profile) if part) or "the top level"


def applied_profile(ctx: click.Context) -> str | None:
    """
    Return the profile whose settings apply, or None without one.

    A profile recorded by init that the config file doesn't define is ignored when the
    file is loaded, so it doesn't count.
    """
    selected = config_provenance(ctx)["profile"]
    defined = {profile for profile, _, _ in settings_layers(ctx)}
    return selected if selected in defined else None


def log_config_context() -> None:
    """
    Log the profile and the event the running command's settings were resolved for.

    Both are resolved before logging is set up, so each command calls this right after
    it. Nothing is logged when neither plays a part in the run.
    """
    ctx = click.get_current_context(silent=True)
    if ctx is None:
        return
    provenance = config_provenance(ctx)
    profile = applied_profile(ctx)
    if profile:
        recorded = " (recorded by init)" if provenance["profile_inherited"] else ""
        logger.info(f"Config profile: {profile}{recorded}")
    if provenance["event"]:
        name, reason = provenance["event"]
        logger.info(f"Event: {name or 'none'} ({reason})")


def unapplied_layers(ctx: click.Context, config_key: str) -> list[Layer]:
    """
    Return the profiles and `on:` blocks that set a key but don't apply to this run.

    config_key is the flat name of the setting, e.g. DBT_FINALIZE_ARTIFACTS_URI.
    """
    selected = applied_profile(ctx)
    event = (config_event(ctx) or (None, ""))[0]
    return [
        Layer(profile, block)
        for profile, block, flat in settings_layers(ctx)
        if config_key in flat and not (profile in (None, selected) and block in (None, event))
    ]
