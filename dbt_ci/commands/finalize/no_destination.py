"""Explain a finalize that has nowhere to upload to."""

import logging
import os

import click

from dbt_ci.cli.config.context import Layer, applied_profile, unapplied_layers
from dbt_ci.cli.config.parser import config_event
from dbt_ci.utilities.ci_event import run_kind

logger = logging.getLogger(__name__)

ARTIFACTS_URI_KEY = "DBT_FINALIZE_ARTIFACTS_URI"


def explain_missing_destination() -> None:
    """
    Say that finalize uploads nothing, as a warning when that looks like a mistake.

    A run without --artifacts-uri may be deliberate: finalize also clears the cache, and a
    config file can give pushes a location and pull requests none. It is a mistake when the
    config file has a location this run missed because no event was recognised or no
    profile was selected, which would otherwise leave the published state stale unnoticed.
    """
    reason = _missed_setting()
    if reason is None:
        logger.info("Nothing to upload: this run has no --artifacts-uri.")
        return
    message = f"Nothing was uploaded: this run has no --artifacts-uri. {reason}"
    logger.warning(message)
    # An annotation follows --log-level like the log line it repeats
    if os.environ.get("GITHUB_ACTIONS") == "true" and logger.isEnabledFor(logging.WARNING):
        # The log of a green step stays folded; an annotation shows on the run's page
        escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        click.echo(f"::warning title=dbt-ci finalize::{escaped}")


def _missed_setting() -> str | None:
    """Return why the config file's artifacts-uri was missed, or None if it wasn't."""
    ctx = click.get_current_context(silent=True)
    if ctx is None:
        return None
    selected = applied_profile(ctx)
    event, event_reason = config_event(ctx) or (None, "")
    layers = unapplied_layers(ctx, ARTIFACTS_URI_KEY)
    if ctx.params.get("event") == "none":
        # This asks for no event block, so missing one is what was wanted
        layers = [layer for layer in layers if layer.event is None]
    elif kind := event or run_kind():
        # Another event's block is not for this run: a push doesn't miss a pull request's
        layers = [layer for layer in layers if layer.event in (None, kind)]

    if event_reason and event is None:
        blocks = [layer for layer in layers if layer.event and layer.profile in (None, selected)]
        if blocks:
            events = " or ".join(sorted({f"--event {layer.event}" for layer in blocks}))
            return (
                f"The config file sets it under {_join(blocks)}, which doesn't apply: "
                f"{event_reason}. If this run should publish, pass {events} (or set "
                "DBT_CI_EVENT)."
            )
    if selected is None:
        profiles = [layer for layer in layers if layer.profile]
        if profiles:
            return (
                f"The config file sets it under {_join(profiles)}, but no profile is "
                "selected. Pass --profile (or set DBT_CI_PROFILE)."
            )
    return None


def _join(layers: list[Layer]) -> str:
    """List the layers' labels in one phrase."""
    return ", ".join(layer.label for layer in layers)
