import logging
import click
from dbt_ci.utilities.cache import CacheManager
from dbt_ci.main import cli
from dbt_ci.cli.config.context import log_config_context
from dbt_ci.cli.namespace import to_namespace
from dbt_ci.cli.config import make_config_callback
from dbt_ci.utilities.logging import setup_logging
from dbt_ci.commands.finalize.index import finalize
from dbt_ci.cli.common_options import common_options, parse_multiple_option

logger = logging.getLogger(__name__)

valid_files = {"manifest", "cache", "log"}


def parse_and_validate_files(value):
    value = parse_multiple_option(value)
    for file in value:
        if file not in valid_files:
            raise click.BadParameter(
                f"Invalid file specified: {file}. Valid options are: {', '.join(valid_files)}"
            )
    return value


@cli.command(name="finalize")
@common_options
@click.option(
    "--artifacts-uri",
    envvar=["DBT_ARTIFACTS_URI", "ARTIFACTS_URI"],
    default=None,
    type=str,
    callback=make_config_callback("DBT_FINALIZE_ARTIFACTS_URI"),
    help=(
        "S3/Object storage URI for storing artifacts like updated manifest.json files (e.g., "
        "s3://my-bucket/dbt-artifacts/). {pr} and {branch} are replaced with the pull "
        "request number and the branch, e.g. gs://my-bucket/dbt-ci-prs/{pr}/"
    ),
)
@click.option(
    "--files",
    envvar=["DBT_FINALIZE_FILES"],
    default=["manifest"],
    multiple=True,
    callback=make_config_callback("DBT_FINALIZE_FILES", then=parse_and_validate_files),
    help=(
        "Specify which files to upload during finalize (default: manifest). Valid options: "
        f"{', '.join(valid_files)}"
    ),
)
@click.option(
    "--force-manifest",
    envvar=["DBT_FINALIZE_FORCE_MANIFEST"],
    is_flag=True,
    default=False,
    callback=make_config_callback("DBT_FINALIZE_FORCE_MANIFEST"),
    help=(
        "Replace the published manifest.json even when it was built from a newer commit "
        "than this run's, e.g. to roll back"
    ),
)
@click.option(
    "--clean-ephemeral",
    "--destroy-ephemeral",
    envvar=["DBT_CLEAN_EPHEMERAL", "DBT_DESTROY_EPHEMERAL"],
    is_flag=True,
    default=False,
    callback=make_config_callback("DBT_FINALIZE_CLEAN_EPHEMERAL"),
    help=(
        "DEPRECATED - use 'dbt-ci ephemeral destroy'. Drop the datasets 'ephemeral' cloned into "
        "before finalizing"
    ),
)
def finalize_cmd(**kwargs):
    """Upload the run's artifacts and clear the cache

    Run it last: it uploads the files chosen with --files (by default the manifest) to
    --artifacts-uri, then clears the cache for the next run.

    \b
    Examples:
        dbt-ci finalize
        dbt-ci finalize --artifacts-uri s3://my-bucket/dbt-artifacts/
        dbt-ci finalize --artifacts-uri gs://my-bucket/dbt-ci-prs/{pr}/
    """
    setup_logging(to_namespace(kwargs).log_level)
    log_config_context()
    args = to_namespace(kwargs, command="finalize")
    if getattr(args, "clean_ephemeral", False):
        logger.warning(
            "--clean-ephemeral is deprecated and will be removed in a future release. "
            "Run 'dbt-ci ephemeral destroy' instead, e.g. in an 'if: always()' step."
        )
    with CacheManager(args).track_report("finalize"):
        return finalize(args)
