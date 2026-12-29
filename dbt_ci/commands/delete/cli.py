from dbt_ci.main import cli
from dbt_ci.utilities.cache import CacheManager
from dbt_ci.cli.common_options import common_options
from dbt_ci.cli.config.context import log_config_context
from dbt_ci.cli.namespace import to_namespace
from dbt_ci.utilities.logging import setup_logging
from dbt_ci.commands.delete.index import delete


@cli.command(name="delete")
@common_options(dry_run_section="delete")
def delete_cmd(**kwargs):
    """Delete removed dbt models

    Uses cached state from 'dbt-ci init' to detect and delete models removed from the project.

    \b
    Examples:
        # Run after init
        dbt-ci init --state-uri gs://bucket/manifest.json --reference-target production
        dbt-ci delete --runner docker

    \b
        # Dry run to preview deletions
        dbt-ci delete --dry-run
    """
    setup_logging(to_namespace(kwargs).log_level)
    log_config_context()
    args = to_namespace(kwargs, command="delete")
    with CacheManager(args).track_report("delete"):
        return delete(args)
