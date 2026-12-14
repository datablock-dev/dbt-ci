"""
Pick the sources `run --mode sources` checks with `dbt source freshness`.

A source is checked when it changed itself, for example a new freshness rule or
loaded_at_field, or when a changed node reads from it, directly or further up. Sources
without a freshness rule are left out: dbt has nothing to check for them.
"""

import logging
from argparse import Namespace
from itertools import chain
from typing import Any

from dbt_ci.graph.dependency_graph import DbtGraph
from dbt_ci.graph.graph_utils import (
    collect_dependencies_to_depth,
    filter_node_ids_by_type,
    get_display_name,
    get_node,
)
from dbt_ci.schema import DependencyGraphNode

logger = logging.getLogger(__name__)

FRESHNESS_RULES = ("warn_after", "error_after")


def sources(
    target_graph: DbtGraph,
    changed_nodes_dict: dict[str, list[str]],
    changed_nodes: list[str],
    args: Namespace,
) -> list[str]:
    """Return the changed sources and the sources changed nodes read, that have a freshness rule."""
    graph = target_graph.to_dict()
    read_by_changed = collect_dependencies_to_depth(graph, changed_nodes, "upstream", depth=None)
    candidates = filter_node_ids_by_type(
        dependency_graph=graph,
        node_type=["source"],
        node_ids=list(dict.fromkeys(chain(changed_nodes, sorted(read_by_changed)))),
    )

    checked = [node_id for node_id in candidates if has_freshness(get_node(graph, node_id))]
    unchecked = [node_id for node_id in candidates if node_id not in checked]
    if unchecked:
        names = ", ".join(sorted(get_display_name(graph, node_id) for node_id in unchecked))
        logger.info(f"Leaving out sources without a freshness rule ({len(unchecked)}): {names}")
    return checked


def has_freshness(node: DependencyGraphNode | None) -> bool:
    """Report whether a source has a warn_after or error_after rule for dbt to check."""
    if node is None:
        return False
    freshness: Any = node.get("freshness")
    if not isinstance(freshness, dict):
        return False
    for rule_name in FRESHNESS_RULES:
        rule = freshness.get(rule_name)
        if isinstance(rule, dict) and rule.get("count") is not None and rule.get("period"):
            return True
    return False
