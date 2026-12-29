import click
from dbt_ci.utilities.cache import CacheManager
from dbt_ci.main import cli
from dbt_ci.cli.common_options import common_options
from dbt_ci.cli.config import make_config_callback
from dbt_ci.cli.config.context import log_config_context
from dbt_ci.cli.namespace import to_namespace
from dbt_ci.utilities.logging import setup_logging
from dbt_ci.commands.run.index import run


@cli.command(name="run")
@common_options
@click.option(
    "--nodes",
    "-n",
    "--mode",
    "-m",
    envvar=["DBT_NODES"],
    type=click.Choice(
        [
            "all",
            "models",
            "seeds",
            "snapshots",
            "tests",
            "sources",
            # "analyses" --> Not yet supported
        ],
        case_sensitive=False,
    ),
    default="all",
    callback=make_config_callback("DBT_RUN_NODES"),
    help=(
        "Run mode for dbt-ci (default: all). 'sources' runs dbt source freshness on the "
        "changed sources and the sources changed nodes read; 'all' leaves it out."
    ),
)
@click.option(
    "--downstream-depth",
    envvar=["DBT_DOWNSTREAM_DEPTH"],
    type=int,
    default=None,
    callback=make_config_callback("DBT_RUN_DOWNSTREAM_DEPTH"),
    help=(
        "How many levels of downstream dependencies to include (dbt's model+N). "
        "Omit for the full downstream graph; 0 runs only what changed."
    ),
)
@click.option(
    "--filters",
    "-f",
    envvar=["DBT_RUN_FILTERS"],
    type=click.Choice(["models", "seeds", "snapshots", "tests"], case_sensitive=False),
    multiple=True,
    default=None,
    callback=make_config_callback("DBT_RUN_FILTERS"),
    help=(
        "Only run the tests that depend on one of these resource types. Repeatable, e.g. "
        "'dbt-ci run --mode tests -f snapshots' runs the tests that read a snapshot."
    ),
)
@click.option(
    "--select",
    "-s",
    envvar=["DBT_RUN_SELECT"],
    multiple=True,
    default=None,
    callback=make_config_callback("DBT_RUN_SELECT"),
    help=(
        "Only build changed nodes (and what they affect) that also match these dbt "
        "selectors, e.g. --select tag:finance. Repeatable; dbt's selector syntax."
    ),
)
@click.option(
    "--exclude",
    envvar=["DBT_RUN_EXCLUDE"],
    multiple=True,
    default=None,
    callback=make_config_callback("DBT_RUN_EXCLUDE"),
    help=(
        "Leave nodes matching these dbt selectors out of the run, e.g. --exclude "
        "tag:ci_skip. Tests of nodes left out are skipped too. Repeatable."
    ),
)
@click.option(
    "--skip-test-only-changes",
    envvar=["DBT_SKIP_TEST_ONLY_CHANGES"],
    is_flag=True,
    default=False,
    callback=make_config_callback("DBT_RUN_SKIP_TEST_ONLY_CHANGES"),
    help=(
        "Don't rebuild a model, seed or snapshot when only its tests changed; run just the "
        "changed tests. Pair with --defer so they can read the production tables."
    ),
)
@click.option(
    "--retries",
    envvar=["DBT_RUN_RETRIES"],
    type=int,
    default=None,
    callback=make_config_callback("DBT_RUN_RETRIES"),
    help=(
        "Retry a failed step up to this many times with `dbt retry`, which reruns only "
        "the nodes that errored, failed or were skipped. Off by default."
    ),
)
def run_cmd(**kwargs):
    """Run modified dbt models

    Uses cached state from 'dbt-ci init' to detect and run modified models.

    \b
    Examples:
        # Run after init
        dbt-ci init --state-uri gs://bucket/manifest.json --reference-target production
        dbt-ci run --runner docker

    \b
        # Simple local run
        dbt-ci run
    """
    setup_logging(to_namespace(kwargs).log_level)
    log_config_context()
    args = to_namespace(kwargs, command="run")
    with CacheManager(args).track_report("run"):
        return run(args)
