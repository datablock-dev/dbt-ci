"""
End-to-end check of `run --mode sources`, which runs `dbt source freshness`.

The production build loads a seed whose rows were loaded in 2020, and a source points at
it. The feature branch gives that source a freshness rule, so `init` sees the source as
changed and `run --mode sources` checks it: an error_after rule fails the run, a
warn_after rule only warns. The rule and loaded_at_field go under the source's config,
which dbt-core reads from 1.10 and dbt v2 requires.

Like test_dbt_versions, it is opt-in and runs against whichever dbt and runner the
environment selects (see dbt_env).
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from .dbt_env import DBT_AVAILABLE, REFERENCE_DBT_BINARY, SKIP_REASON, dbt_ci, run_dbt

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.requires_dbt,
    pytest.mark.skipif(not DBT_AVAILABLE, reason=SKIP_REASON),
]

DBT_PROJECT = """
name: demo
version: 1.0.0
profile: demo
model-paths: ["models"]
seed-paths: ["seeds"]
seeds:
  demo:
    orders_raw:
      +column_types:
        loaded_at: timestamp
"""

SOURCES = """
version: 2
sources:
  - name: raw
    schema: main
    tables:
      - name: orders
        identifier: orders_raw
        config:
          loaded_at_field: loaded_at{rule}
"""


def git(repo: Path, *args: str) -> None:
    """Run a git command in the given repository."""
    subprocess.run(
        ["git", "-c", "user.email=ci@example.com", "-c", "user.name=ci", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def make_project(tmp_path: Path, rule: str) -> Path:
    """
    Build a repo whose main branch is deployed to the `main` schema, and whose feature
    branch adds the given freshness rule to the raw.orders source.
    """
    repo = tmp_path / "repo"
    dbt_dir = repo / "dbt"
    (dbt_dir / "models").mkdir(parents=True)
    (dbt_dir / "seeds").mkdir()
    (dbt_dir / "dbt_project.yml").write_text(DBT_PROJECT)
    warehouse = tmp_path / "warehouse.duckdb"
    (dbt_dir / "profiles.yml").write_text(
        "demo:\n"
        "  target: dev\n"
        "  outputs:\n"
        f"    dev: {{type: duckdb, path: '{warehouse}', schema: ci}}\n"
        f"    prod: {{type: duckdb, path: '{warehouse}', schema: main}}\n"
    )
    (dbt_dir / "seeds" / "orders_raw.csv").write_text("id,loaded_at\n1,2020-01-01 00:00:00\n")
    (dbt_dir / "models" / "sources.yml").write_text(SOURCES.format(rule=""))
    (dbt_dir / "models" / "stg_orders.sql").write_text(
        "select * from {{ source('raw', 'orders') }}\n"
    )
    (repo / ".gitignore").write_text("target/\nlogs/\nstate/\n")

    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")

    # The model reads the seed through a source, which dbt does not order: seed first
    for command in ("seed", "build"):
        build = run_dbt(
            [
                command,
                "--project-dir",
                str(dbt_dir),
                "--profiles-dir",
                str(dbt_dir),
                "--target",
                "prod",
            ],
            cwd=repo,
            mount=tmp_path,
            binary=REFERENCE_DBT_BINARY,
            check=False,
        )
        assert build.returncode == 0, build.stdout + build.stderr
    (repo / "state").mkdir()
    shutil.copy(dbt_dir / "target" / "manifest.json", repo / "state" / "manifest.json")
    shutil.rmtree(dbt_dir / "target")

    origin = tmp_path / "origin.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(origin)], check=True)
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "fetch", "-q", "origin")

    git(repo, "checkout", "-qb", "feature")
    (dbt_dir / "models" / "sources.yml").write_text(SOURCES.format(rule=rule))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "add a freshness rule")
    return repo


def output(result: subprocess.CompletedProcess) -> str:
    """Return everything a dbt-ci run printed."""
    return result.stdout + result.stderr


def init_and_run(repo: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    """Run init against the production state, then `run --mode sources`."""
    cache_dir = tmp_path / "cache"
    init = dbt_ci(
        repo,
        cache_dir,
        tmp_path,
        "init",
        "--state",
        "state",
        "--reference-target",
        "prod",
        "--base-ref",
        "main",
    )
    assert init.returncode == 0, output(init)
    assert "orders [source]" in output(init), output(init)
    return dbt_ci(repo, cache_dir, tmp_path, "run", "--state", "state", "--mode", "sources")


def test_stale_source_fails_the_run(tmp_path: Path):
    """An error_after rule the data breaks fails `run --mode sources`."""
    repo = make_project(
        tmp_path, "\n          freshness:\n            error_after: {count: 1, period: day}"
    )
    run = init_and_run(repo, tmp_path)
    run_output = output(run)
    assert run.returncode == 1, run_output
    assert "dbt source freshness failed" in run_output, run_output


def test_warn_after_only_warns(tmp_path: Path):
    """A warn_after rule reports the stale source without failing the run."""
    repo = make_project(
        tmp_path, "\n          freshness:\n            warn_after: {count: 1, period: day}"
    )
    run = init_and_run(repo, tmp_path)
    run_output = output(run)
    assert run.returncode == 0, run_output
    assert "Successfully ran 1 sources(s)" in run_output, run_output
