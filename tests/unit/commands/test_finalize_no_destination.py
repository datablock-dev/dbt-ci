"""Tests for what finalize says when a run has no --artifacts-uri."""

import json
import os

import pytest
from click.testing import CliRunner

from dbt_ci.main import cli

PROFILES = """
profiles:
  prod:
    on:
      push:
        finalize:
          artifacts-uri: gs://bucket/state/
  sandbox:
    finalize:
      artifacts-uri: gs://bucket/sandbox/
"""
TOP_LEVEL = """
on:
  push:
    finalize:
      artifacts-uri: gs://bucket/state/
"""
MANUAL = "workflow_dispatch"


@pytest.fixture
def finalize(tmp_path, monkeypatch, caplog):
    """Return a function running finalize for a GitHub Actions event, giving its output."""
    for key in list(os.environ):
        if key.startswith(("DBT_", "GITHUB_", "GITLAB_", "CI_", "BUILDKITE")):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setenv("DBT_CI_CACHE_DIR", str(cache))
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps({"repository": {"default_branch": "main"}}))

    def run(config, event, *args, ref="refs/heads/main"):
        (tmp_path / "dbt-ci.config.yaml").write_text(config, encoding="utf-8")
        (cache / "target_manifest.json").write_text('{"nodes": {}}')
        env = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_EVENT_NAME": event,
            "GITHUB_REF": ref,
            "GITHUB_EVENT_PATH": str(payload),
        }
        before = set(os.environ)
        result = CliRunner().invoke(cli, ["finalize", *args], env=env)
        for key in set(os.environ) - before:  # what loading the config file injected
            os.environ.pop(key)
        assert result.exit_code == 0, result.output
        log = (cache / "dbt-ci.log").read_text() if (cache / "dbt-ci.log").exists() else ""
        return result.output + log

    return run


def test_manual_run_warns_that_the_push_block_was_missed(finalize):
    """A manual run is no event, so the warning names the block, the trigger and the fix."""
    output = finalize(TOP_LEVEL, MANUAL)
    assert "::warning title=dbt-ci finalize::Nothing was uploaded" in output
    assert "'on: push', which doesn't apply" in output
    assert "(workflow_dispatch)" in output
    assert "--event push" in output


def test_push_to_another_branch_names_the_default_branch(finalize):
    """The warning says which branch would have counted."""
    output = finalize(TOP_LEVEL, "push", ref="refs/heads/develop")
    assert "push to 'develop', not the default branch 'main'" in output
    assert "::warning" in output


def test_the_block_of_the_selected_profile_is_named(finalize):
    """A profile's own `on:` block is found, and other profiles are left out of it."""
    output = finalize(PROFILES, MANUAL, "--profile", "prod")
    assert "'on: push' in profile 'prod'" in output
    assert "sandbox" not in output


def test_warns_when_no_profile_is_selected(finalize):
    """Settings that only profiles have need one selected."""
    output = finalize(PROFILES, "push")
    assert "'on: push' in profile 'prod', profile 'sandbox', but no profile is selected" in output
    assert "--profile" in output


@pytest.mark.parametrize(
    "config, event, args",
    [
        (TOP_LEVEL, "pull_request", ()),
        (TOP_LEVEL, "schedule", ()),
        (TOP_LEVEL, MANUAL, ("--event", "none")),
        (PROFILES, "pull_request", ("--profile", "prod")),
        ("target: dev\n", MANUAL, ()),
    ],
)
def test_a_deliberate_run_without_a_destination_does_not_warn(finalize, config, event, args):
    """A recognised event without a location, `--event none` or no location at all is fine."""
    output = finalize(config, event, *args)
    assert "Nothing was uploaded" not in output
    assert "::warning" not in output


def test_naming_the_event_applies_the_block(finalize):
    """`--event push` on a manual run gives finalize its destination (here a dry run)."""
    output = finalize(TOP_LEVEL, MANUAL, "--event", "push", "--dry-run")
    assert "Nothing" not in output


def test_the_event_and_the_profile_are_logged(finalize):
    """Both are resolved before logging starts, and still reach the log."""
    output = finalize(PROFILES, "pull_request", "--profile", "prod")
    assert "Config profile: prod" in output
    assert "Event: pull-request (GitHub Actions pull request)" in output
