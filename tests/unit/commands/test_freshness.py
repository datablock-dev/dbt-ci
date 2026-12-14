"""Unit tests for `run --mode sources`: which sources it checks and the command it runs."""

from argparse import Namespace
from unittest.mock import MagicMock, patch

from dbt_ci.commands.run.freshness import has_freshness, sources
from dbt_ci.commands.run.run import run_nodes
from dbt_ci.graph.parser import generate_dependency_graph

FRESH = {"warn_after": {"count": 1, "period": "day"}, "error_after": {"count": None}}
# What dbt writes for a source with no freshness rule
NO_RULE = {
    "warn_after": {"count": None, "period": None},
    "error_after": {"count": None, "period": None},
    "filter": None,
}


def _source(table: str, freshness: dict | None, in_config: bool = False) -> dict:
    """Build a manifest source in schema `raw`, its rule on the source or in its config."""
    entry = {
        "name": table,
        "resource_type": "source",
        "package_name": "demo",
        "source_name": "raw",
        "fqn": ["demo", "staging", "raw", table],
        "config": {"freshness": freshness} if in_config else {},
        "columns": {},
    }
    if not in_config:
        entry["freshness"] = freshness
    return entry


def _model(name: str, parents: list[str]) -> dict:
    """Build a manifest model reading the given nodes."""
    return {
        "name": name,
        "resource_type": "model",
        "fqn": ["demo", name],
        "original_file_path": f"models/{name}.sql",
        "config": {},
        "columns": {},
        "depends_on": {"macros": [], "nodes": parents},
    }


def _graph() -> dict:
    """
    Parse a project where mart reads stg_orders and stg_customers, which read sources.

    raw.orders has a freshness rule, raw.customers has none, raw.events keeps its rule in
    its config (dbt >= 1.10) and is read by stg_events, which nothing changed reads.
    """
    sources_ = {
        "source.demo.raw.orders": _source("orders", FRESH),
        "source.demo.raw.customers": _source("customers", NO_RULE),
        "source.demo.raw.events": _source("events", FRESH, in_config=True),
    }
    nodes = {
        "model.demo.stg_orders": _model("stg_orders", ["source.demo.raw.orders"]),
        "model.demo.stg_customers": _model("stg_customers", ["source.demo.raw.customers"]),
        "model.demo.stg_events": _model("stg_events", ["source.demo.raw.events"]),
        "model.demo.mart": _model("mart", ["model.demo.stg_orders", "model.demo.stg_customers"]),
    }
    parent_map = {node_id: node["depends_on"]["nodes"] for node_id, node in nodes.items()}
    parent_map.update({source_id: [] for source_id in sources_})
    child_map = {
        node_id: [child for child, parents in parent_map.items() if node_id in parents]
        for node_id in parent_map
    }
    return generate_dependency_graph(
        {
            "metadata": {},
            "nodes": nodes,
            "sources": sources_,
            "macros": {},
            "parent_map": parent_map,
            "child_map": child_map,
        }
    )


def select(changed: list[str]) -> list[str]:
    """Return the sources the sources step picks for the given changed nodes."""
    graph = MagicMock()
    graph.to_dict.return_value = _graph()
    return sources(graph, {"modified_nodes": changed}, changed, Namespace())


class TestSourceSelection:
    """Test which sources `--mode sources` checks."""

    def test_sources_read_further_up_are_checked(self):
        """mart reads raw.orders through stg_orders, so its freshness is checked."""
        assert select(["model.demo.mart"]) == ["source.demo.raw.orders"]

    def test_sources_without_a_rule_are_left_out(self, caplog):
        """raw.customers has no rule, so dbt would have nothing to check."""
        with caplog.at_level("INFO"):
            assert select(["model.demo.stg_customers"]) == []
        assert "without a freshness rule (1): customers" in caplog.text

    def test_a_changed_source_is_checked(self):
        """A source that changed itself is checked, its rule read from its config."""
        assert select(["source.demo.raw.events"]) == ["source.demo.raw.events"]

    def test_unrelated_sources_are_not_checked(self):
        """raw.events feeds nothing that changed."""
        assert "source.demo.raw.events" not in select(["model.demo.mart"])


class TestHasFreshness:
    """Test which freshness configs give dbt something to check."""

    def test_error_after_alone_is_a_rule(self):
        """Either rule is enough."""
        node = {"freshness": {"error_after": {"count": 2, "period": "hour"}}}
        assert has_freshness(node)  # type: ignore[arg-type]

    def test_empty_rules_are_not(self):
        """dbt writes null counts for a source with no rule."""
        assert not has_freshness({"freshness": NO_RULE})  # type: ignore[arg-type]

    def test_missing_freshness_is_not(self):
        """Older graphs or other resource types have no freshness key."""
        assert not has_freshness({})  # type: ignore[arg-type]
        assert not has_freshness(None)


class TestSourcesStep:
    """Test the dbt command `--mode sources` runs."""

    def run(self, mode: str) -> list[list[str]]:
        """Run run_nodes on a change to mart and return the dbt commands it ran."""
        executed: list[list[str]] = []
        graph = MagicMock()
        graph.to_dict.return_value = _graph()
        with (
            patch(
                "dbt_ci.commands.run.run.resolve_dbt_commands", side_effect=lambda cmd, _args: cmd
            ),
            patch(
                "dbt_ci.commands.run.run.run_dbt_command",
                side_effect=lambda command_args, runner_config: executed.append(command_args),
            ),
            patch("dbt_ci.commands.run.run.record_run_times"),
        ):
            run_nodes(
                Namespace(nodes=mode, dry_run=False, downstream_depth=None, filters=None),
                graph,
                ["model.demo.mart"],
                {"modified_nodes": ["model.demo.mart"]},
            )
        return executed

    def test_runs_source_freshness_on_the_picked_sources(self):
        """The step is `dbt source freshness`, selecting sources with the source: method."""
        assert self.run("sources") == [
            ["source", "freshness", "--select", "source:demo.raw.orders"]
        ]

    def test_all_does_not_check_freshness(self):
        """A source's freshness depends on its loader, not on the change, so `all` skips it."""
        assert all(command[0] != "source" for command in self.run("all"))
