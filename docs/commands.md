# Commands

[← dbt-ci](../README.md) · [GitHub Action](github-action.md) · [Installation](installation.md) · **Commands** · [Configuration](configuration.md) · [Runners](runners.md) · [State storage](state-storage.md) · [CI/CD examples](ci-examples.md)

All commands share a set of **common options** (see [Common Options](configuration.md#common-options)). Command-specific flags are listed under each command.

---

## `init` - Initialize State

Creates initial state from your dbt project. **Always run this first.** Downloads reference manifest from cloud storage (if specified) and creates a local cache for subsequent commands.

```bash
dbt-ci init \
  --dbt-project-dir dbt \
  --profiles-dir dbt \
  --state-uri gs://my-bucket/manifest.json \
  --reference-target production \
  --state dbt/.dbtstate
```

**Flags:**

| Flag | Aliases | Env Var(s) | Default | Description |
|------|---------|-----------|---------|-------------|
| `--reference-target` | `--ref-target` | `DBT_REFERENCE_TARGET` | `None` | dbt target for the production/reference manifest |
| `--reference-path` | | `DBT_REFERENCE_PATH` | `reference` | **Deprecated — no effect.** The reference compile writes to dbt's own target path |
| `--reference-vars` | `--ref-vars` | `DBT_REFERENCE_VARS` | `None` | Variables to pass to dbt when compiling the reference manifest (YAML string or file path) |
| `--state-uri` | | `DBT_STATE_URI`, `STATE_URI` | `None` | Remote URI for the state manifest (e.g. `gs://bucket/manifest.json`, `s3://bucket/manifest.json`) |
| `--target-compile` | | `DBT_TARGET_COMPILE` | `false` | Run the second compile pass against the actual target |
| `--skip-reference-compile` | | `DBT_SKIP_REFERENCE_COMPILE` | `false` | Skip the compile pass against the reference/production state |
| `--comparison-strategy` | `--comparison` | `DBT_COMPARISON_STRATEGY` | `hybrid` | Strategy for detecting changed nodes: `dbt`, `git`, or `hybrid` |
| `--base-ref` | | `DBT_CI_BASE_REF` | Auto-detected | Base branch to diff against (e.g. `main`). Auto-detected from `GITHUB_BASE_REF` or git if not set |
| `--compare-to` | | `DBT_COMPARE_TO` | `auto` | What to compare the pull request against: `auto`, `merge-base` or `latest`. See [Comparing against the merge base](#comparing-against-the-merge-base) |

> All [common options](configuration.md#common-options) also apply.

**Git comparison and clone depth:** the `git` and `hybrid` strategies diff `origin/<base-ref>...HEAD` — the merge base — so only the commits on your branch count as changes. Shallow clones often don't contain the merge base, so dbt-ci fetches more history in steps (50, then 200, then 1,000 more commits) until it finds it. If it still can't, it falls back to a direct diff against the latest base branch and logs a **warning**: changes merged into the base branch since this branch was created may then be counted as this branch's own. Fetching full history up front (`actions/checkout` with `fetch-depth: 0`, or `GIT_DEPTH: 0` in GitLab CI) avoids the extra fetches entirely.

**State built by another dbt version:** `init` compares the dbt version recorded in the manifest it compares against (the stored state, or a manifest archived for the merge base) with the one it runs. A merge base it compiles itself uses the same dbt, so it never differs. When they differ, it logs a **warning** with the `dbt` and `hybrid` strategies and the report says so: dbt's `state:modified` can flag unchanged nodes as modified across dbt versions (e.g. [dbt-core#16133](https://github.com/dbt-labs/dbt-core/issues/16133)), so the change set may be larger than the branch's changes. Rebuild the state with the dbt version CI uses (for example right after upgrading dbt), or use `--comparison-strategy git`, which only reads the git diff.

### Comparing against the merge base

While a pull request is open, others keep merging and deploying. Compared with the latest
production manifest, everything deployed since the branch was created would show up as
part of the pull request (and the `dbt` strategy would build it). So by default `init`
compares against the project as it was at the commit the branch started from, its
**merge base**. `--compare-to` controls this:

| `--compare-to` | Compared against |
|---|---|
| `auto` (default) | The merge base when git shows the branch has commits of its own; otherwise (e.g. a deploy job on `main`, or no git) the latest state |
| `merge-base` | Always the merge base, with a warning when it can't be used |
| `latest` | The latest state, as dbt-ci did before |

dbt-ci finds the merge base with git (fetching more history in a shallow clone) and then
its manifest, in this order:

1. **A manifest kept for that commit**, next to the state: for
   `--state-uri gs://my-bucket/dbt-state/manifest.json` that is
   `gs://my-bucket/dbt-state/<commit>/manifest.json` (for a local `--state` directory,
   `<state>/<commit>/manifest.json`). [`finalize`](#finalize---finalize-state) keeps these
   copies automatically. If the merge base itself has none, the nearest of the 50 base-branch
   commits before it is used, so deploys that run on every merge and batched deploys both
   work, with squash or merge commits.
2. **The merge base, compiled for this run**, if no copy is kept: dbt-ci checks it out into a
   temporary git worktree and runs `dbt parse` (and `dbt deps` when the project has
   packages) with the reference target and vars, then removes the worktree. This needs no
   setup but costs a parse per run, and isn't available with the Docker runner.
3. **The latest state**, as with `--compare-to latest`.

Only the comparison uses the merge base. `--defer`, `delete`, `ephemeral` and `report`'s
exposure impact keep using the latest state, which describes the tables that exist today.
The merge base's manifest is written to `<dbt-project-dir>/.dbtstate-baseline/`, and the
report names it, e.g. *"Compared against the manifest archived for the merge base
5ec9c529d61a."*

How git's file-level changes are mapped to nodes:

- **Moved or renamed files** are reported by git as a delete of the old path plus an add of the new one. dbt identifies nodes by `unique_id`, which a move does not change, so a node that still exists in the target manifest is treated as **modified**, not deleted and re-added. Only nodes that are really gone are reported as deleted (and dropped by `delete`).
- **Macro changes** select every node that calls the changed macro, directly or through another macro.
- **YAML-only changes** (config, contracts, columns in a `schema.yml`) select the model the YAML configures. With `git`, every model configured by a changed YAML file is selected; with `hybrid`, only those that dbt also flags as modified.
- **Config in `dbt_project.yml`** (e.g. `models: {my_project: {+materialized: table}}`) selects every node whose config differs from the reference in a key the change touched, compared with the file at the merge base. Only those keys count, so environment-specific differences in other keys stay out. `vars` and other top-level settings aren't mapped to nodes this way.
- **Package files** (`packages.yml`, `dependencies.yml`, `package-lock.yml`): a version change alters macros git can't map to nodes, so `hybrid` keeps the nodes dbt flags as modified. `git` has no dbt comparison to rely on, so use `hybrid` or `dbt` when package upgrades should select the nodes they affect.
- **`--dbt-project-dir`** is matched as a directory relative to the repository root, so `dbt`, `./dbt`, `dbt/` and an absolute path behave the same, and files in look-alike folders such as `analytics_dbt/` are ignored.

### Why is a node in the change set?

`init` records why each node is modified, new or deleted, and `init`'s log, `run`'s log
and the report show it next to the node. The evidence depends on the comparison strategy:

| Reason | Meaning |
|---|---|
| `` `models/stg.sql` changed `` (or `added`, `deleted`) | The node's own file changed on this branch (`git`, `hybrid`) |
| ``properties in `models/schema.yml` changed`` | The YAML file holding the node's properties changed (`git`, `hybrid`) |
| ``uses changed macro `cents_to_dollars` `` | A macro the node calls, directly or through another macro, changed (`git`, `hybrid`) |
| `moved or renamed` | The node's file moved; its unique_id is unchanged (`git`, `hybrid`) |
| ``config in `dbt_project.yml` changed: `materialized` `` | A config the node inherits from `dbt_project.yml` changed (`git`, `hybrid`) |
| ``flagged by dbt after `packages.yml` changed`` | A package file changed and dbt flagged the node (`hybrid`) |
| `code differs from the reference manifest` | The node's code differs from the reference (`dbt`) |
| ``config differs: `materialized` `` | These config keys differ from the reference (`dbt`) |
| `not in the reference manifest` / `no longer in the project` | A new or deleted node (`dbt`) |
| `flagged by dbt's state comparison` | dbt flagged the node, but the manifests don't show what differs (e.g. a description or contract) |
| `not changed on this branch: ...` | The code differs from the reference, but this branch never touched the file (`dbt`) |

The last one points at drift. The difference comes from the base branch and the reference
manifest being out of step, for example a change merged into `main` after this branch was
created, or one that isn't deployed yet, not from this pull request. dbt-ci only says this
when it can diff the branch against its merge base (see
[Git comparison and clone depth](#init---initialize-state)); without git, the reason is left
out rather than guessed.

`run` also explains nodes it selects because of a changed node:

```
MODIFIED NODES:
  • stg: `models/staging/stg.sql` changed
DEPENDENCY NODES:
  • raw: used by `stg`
  • agg: downstream of `stg`
  • not_null_agg_n: tests `agg`
```

---

## `run` - Run Modified Models

Detects and runs models that have changed. Uses cached state from `init`, and fails if `init` has not run.

```bash
dbt-ci run --dbt-project-dir dbt --mode models
```

**Flags:**

| Flag | Aliases | Env Var(s) | Default | Description |
|------|---------|-----------|---------|-------------|
| `--mode` | `-m`, `--nodes`, `-n` | `DBT_NODES` | `all` | What to run: `all`, `models`, `seeds`, `snapshots`, `tests`, or `sources` to check source freshness (not part of `all`). See [Checking source freshness](#checking-source-freshness) |
| `--downstream-depth` | | `DBT_DOWNSTREAM_DEPTH` | Full graph | How many levels of downstream dependencies to include (dbt's `model+N`) |
| `--filters` | `-f` | `DBT_RUN_FILTERS` | `None` | Only run the tests that depend on one of these resource types (repeatable, choices: `models`, `seeds`, `snapshots`, `tests`). E.g. `--mode tests -f snapshots` runs only the tests that read a snapshot |
| `--select` | `-s` | `DBT_RUN_SELECT` | `None` | Only build changed nodes (and what they affect) that also match these dbt selectors (repeatable). See [Narrowing a run](#narrowing-a-run) |
| `--exclude` | | `DBT_RUN_EXCLUDE` | `None` | Leave nodes matching these dbt selectors out of the run (repeatable) |
| `--skip-test-only-changes` | | `DBT_SKIP_TEST_ONLY_CHANGES` | `false` | Don't rebuild a model, seed or snapshot when only its tests changed; run just the changed tests. See [Skipping test-only changes](#skipping-test-only-changes) |
| `--retries` | | `DBT_RUN_RETRIES` | `0` | Retry a failed step up to this many times with `dbt retry`, which reruns only the nodes that errored, failed or were skipped. See [Retrying failed steps](#retrying-failed-steps) |

With `--mode all`, the steps run in dependency order: **seeds → snapshots → models → tests**, so models built on a changed snapshot read its new state and tests run once everything they check exists. The test step runs both data tests and dbt unit tests (dbt ≥ 1.8).

### Checking source freshness

`--mode sources` runs [`dbt source freshness`](https://docs.getdbt.com/reference/commands/source)
on the sources the pull request touches:

```bash
dbt-ci run --mode sources
```

- It checks every source that changed itself (a new freshness rule or `loaded_at_field`,
  say) and every source a changed node reads, directly or further up.
- Sources without a `warn_after` or `error_after` rule are left out and logged, since
  dbt has nothing to check for them.
- A source past its `error_after` fails the run; one past only its `warn_after` is
  reported and the run passes, as with dbt itself.
- `--select` and `--exclude` narrow the sources as they do any other step. `--filters`
  and `--downstream-depth` don't apply.
- It is not part of `--mode all`. A source's freshness depends on whatever loads it, not
  on the pull request, so it runs only when asked for, usually as its own CI step.
- With `--retries`, a failed freshness check reruns the whole command: `dbt retry`
  cannot resume `dbt source freshness`.

### Limiting blast radius

By default a change selects its **entire** downstream graph. On a large project a change
to a core staging model therefore rebuilds almost everything, which is the opposite of
what change-based CI is for. `--downstream-depth` caps how far a change propagates:

```bash
dbt-ci run --downstream-depth 0   # only what changed
dbt-ci run --downstream-depth 1   # changed models and their direct children
dbt-ci run --downstream-depth 2   # two levels out
dbt-ci run                        # unlimited (default)
```

For a chain `customers → l1 → l2 → l3` where only `customers` changed:

| Flag | Models run |
|------|------------|
| `--downstream-depth 0` | `customers` |
| `--downstream-depth 1` | `customers`, `l1` |
| `--downstream-depth 2` | `customers`, `l1`, `l2` |
| *(omitted)* | `customers`, `l1`, `l2`, `l3` |

New and deleted nodes are always included regardless of depth — a new model has to run
whether or not anything depends on it yet. Every seed, snapshot and model the run builds
also gets its data and unit tests, even though a test sits one level below the node it
checks.

Deleted nodes no longer exist in the target manifest, so `run` does not look for their
downstream nodes there. A node that depended on a deleted one has changed itself (its `ref`
or test arguments differ) and is picked up as modified or new. This also covers generic
tests whose arguments changed: dbt gives them a new `unique_id`, so they show up as one
deleted and one new test.

### Narrowing a run

`--select` and `--exclude` take dbt's own selector syntax (`tag:`, `path:`, `package:`,
graph operators, ...) and narrow what dbt-ci picked:

```bash
dbt-ci run --exclude tag:ci_skip            # keep heavy or slow models out of CI
dbt-ci run --select path:models/finance     # only the finance part of this change
```

- `--select` keeps only the changed nodes, and the nodes built because of them, that also
  match. `--exclude` leaves matching nodes out and wins over `--select`.
- Tests follow the nodes they check: with `--select` a test stays when it or a node it
  tests matches; with `--exclude` it is left out when it matches or everything it tests
  was excluded.
- Nodes downstream of an excluded node still run when they changed or depend on another
  change; with `--defer` they read the production version of the excluded node.
- dbt-ci resolves the selectors with `dbt ls` (also in a dry run, since it only reads the
  project) and logs what each step leaves out.

In the config file they go under `run:` as a list or a space-separated string:

```yaml
run:
  exclude:
    - tag:ci_skip
```

### Skipping test-only changes

A model's data tests live in its YAML properties file. Editing a test there can mark the
model itself as modified: the `git` strategy marks every node configured in a changed YAML
file, and `hybrid` keeps a model dbt flags when its YAML file changed. The model and
everything downstream of it is then rebuilt just to run one new or changed test.

`--skip-test-only-changes` is off by default. Turn it on if you'd rather keep warehouse
costs down. It leaves a modified model, seed or snapshot out of the build when nothing
that defines it changed apart from its tests:

- its own file (`.sql`, `.py` or `.csv`) is unchanged,
- no macro it uses changed,
- its entry in its YAML properties file matches the base branch once `tests` /
  `data_tests` are removed, at the resource, column and version level, and
- `dbt_project.yml`, `packages.yml`, `dependencies.yml` and `package-lock.yml` are
  unchanged (if any of them changed, every changed node is built).

The changed tests still run. Nodes downstream of a skipped node aren't rebuilt because of
it. Anything the check can't confirm, such as properties moved to another file or a git
diff that fails, keeps the node in the build.

```bash
dbt-ci run --skip-test-only-changes --defer
```

The skipped model isn't built in the CI target, so its tests need a table to query. Use
`--defer` so they read the production table, or create the tables first with
[`ephemeral`](#ephemeral---ephemeral-environment).

In the [report](#report---summarise-the-run), a skipped node is still listed as modified,
with *not rebuilt: only its tests changed* after the reasons `init` recorded, and its
recorded build time counts towards the [run time](#run-time) the pull request skipped.

### Retrying failed steps

A warehouse timeout, a rate limit or a lock held by another job can fail a CI run that
would pass a minute later. `--retries` retries a failed step with
[`dbt retry`](https://docs.getdbt.com/reference/commands/retry), which reruns only the
nodes that errored, failed or were skipped, not the ones that already succeeded:

```bash
dbt-ci run --retries 2
```

```yaml
run:
  retries: 2
```

- Retries apply to each step (seeds, snapshots, models, tests) on its own. Once a retry
  succeeds, the run carries on with the next step; if every retry fails, the run fails
  with the last retry's error.
- `dbt retry` runs with the selection, target, vars, state and defer setting of the
  failed command.
- When the failed command wrote no `run_results.json` of its own, for example because
  it couldn't connect to the warehouse, there is nothing for `dbt retry` to resume, so
  dbt-ci reruns the command itself.
- Every attempt's node times count towards the [run time](#run-time).

Retries are off by default. A SQL error or a failing data test fails the same way every
time, so each retry costs time without changing the outcome; failing tests are retried
too, because `dbt retry` reruns them.

> All [common options](configuration.md#common-options) also apply.

**Examples:**
```bash
# Run only modified models
dbt-ci run --mode models

# Run modified models with defer to production
dbt-ci run --mode models --defer

# Run all modified resources (models, tests, seeds, etc.)
dbt-ci run --mode all

# With Docker
dbt-ci run --runner docker --mode models

# Retry a failed step up to twice with dbt retry
dbt-ci run --retries 2
```

---

## `ephemeral` - Ephemeral Environment

`ephemeral` has two subcommands: `create` builds the environment and `destroy` tears it
down. Plain `dbt-ci ephemeral` (no subcommand) still means `create`, so existing pipelines
keep working. Options go after the subcommand (`dbt-ci ephemeral destroy --target ci`).

Both subcommands are dry runs when `ephemeral.dry-run` is `true` in the config file,
without making `run` one; `--dry-run` on the command line still wins, and without the key
the top-level `dry-run` applies (see [Sections](configuration.md#sections)):

```yaml
ephemeral:
  dry-run: true
```

### `ephemeral create`

Clones changed models and their downstream dependencies into an isolated target schema using **`dbt clone`**, allowing integration testing without affecting production. Uses cached state from `init`.

> **Important:** `--target` and `--vars` must match the environment you want to clone into. The clone operation reads your `profiles.yml` to determine the target database/schema — if these are wrong, models will be cloned to the wrong location or the command will fail.

```bash
dbt-ci ephemeral create \
  --target my-pr-env \
  --vars '{"use_production_data":"false"}'
```

**How it works:**
1. Reads the cached change set from `init`
2. Builds a selection of all affected models, their direct parents and their downstream dependencies. Seeds that `run` builds itself are excluded, so `dbt seed` never lands on a cloned view
3. Runs `dbt clone --select <nodes>` targeting the specified environment
4. The cloned tables/views can then be used as the base for subsequent `dbt run` commands in the PR environment
5. Records the datasets it cloned into, as dbt resolved them for the target it cloned into, so `ephemeral destroy` can drop them later

If `dbt clone` fails, `ephemeral` exits with a non-zero code on every runner. If the change set selects no models or snapshots (for example, a PR that only adds or changes seeds and their tests), `ephemeral` skips `dbt clone` and exits successfully. `run` then seeds and tests those seeds as usual.

**Flags:**

| Flag | Aliases | Env Var(s) | Default | Description |
|------|---------|-----------|---------|-------------|
| `--keep-env` | | `DBT_KEEP_ENV` | `false` | **Deprecated — no effect.** Creating the environment never destroys it; use `ephemeral destroy` to tear it down |

> All [common options](configuration.md#common-options) also apply.

### `ephemeral destroy`

Drops the schemas (datasets) that `ephemeral create` cloned into, on any adapter (see
[How dbt-ci drops relations](#how-dbt-ci-drops-relations)). Schemas used by any node in
the reference (production) manifest are never dropped, and a failed teardown fails the
step.

```yaml
- name: Tear down ephemeral environment
  if: ${{ always() }}
  run: dbt-ci ephemeral destroy
```

- Run it in the **same job** as `ephemeral create`: the list of cloned datasets lives in
  the dbt-ci cache (see [Cache Location](configuration.md#cache-location)).
- Use `if: always()` so a failed `run` step doesn't leave the datasets behind.
- It doesn't upload anything or clear the cache, so it can run before or after `finalize`,
  and a failed teardown can be retried by running it again.
- `--target` defaults to the one `init` recorded. With `--dry-run` (or `ephemeral.dry-run`
  in the config file) it only lists the datasets it would drop.

> All [common options](configuration.md#common-options) also apply.

---

## `delete` - Delete Removed Models

Detects and deletes models that have been removed from the project. Uses cached state from `init`.

```bash
dbt-ci delete --dry-run  # preview what will be deleted
dbt-ci delete            # execute deletions
```

The tables dropped are the ones in the **reference** manifest (usually production), so run the real delete only after the removal is merged, and use `--dry-run` everywhere else.

`delete.dry-run` in the config file does the same as `--dry-run` for `delete` alone, so a
pull request can preview deletions while `run` still builds. It wins over the top-level
`dry-run`, and `--dry-run` on the command line wins over both:

```yaml
on:
  pull-request:
    delete:
      dry-run: true
```

A node is only dropped if it is really gone from the current project. Nodes that still exist in the target manifest (for example a model whose file was moved or renamed, which git reports as delete + add) are skipped, as are relations that another target node still builds (for example through an `alias`). `delete` fails if `init` has not run, instead of passing without doing anything. The connection comes from the `profile` named in `dbt_project.yml` and the `--target` output in `profiles.yml`; see [How dbt-ci drops relations](#how-dbt-ci-drops-relations).

### How dbt-ci drops relations

`delete` and `ephemeral destroy` work on every dbt adapter:

- **BigQuery** uses dbt-ci's native connector (`pip install 'dbt-ci[gcp]'`), as before.
- **Every other adapter** (Snowflake, Databricks, Redshift, Postgres, DuckDB, ...) drops
  through dbt itself, with `dbt run-operation` and the adapter's own `get_drop_sql` and
  `drop_schema` macros. The DDL is therefore exactly what dbt would run for that adapter
  (`DROP TABLE` or `DROP VIEW`, `CASCADE`, quoting), and dbt-ci needs no warehouse SDK.

`run-operation` only runs macros that belong to a project, so dbt-ci writes a small helper
project to `<dbt-project-dir>/target/dbt_ci_operations` that holds its macros and uses
your profile. Your own project is not modified, and the helper ignores itself in git. It
runs through the same runner as every other dbt command; with `--runner docker`, the
dbt project directory has to be mounted with `--docker-volumes` (or located with
`DBT_PROJECT_DIR` in `--docker-env`).

Relations that no longer exist are skipped, so a teardown or delete can be re-run safely.

**Flags:**

> Only [common options](configuration.md#common-options) apply — no command-specific flags.

---

## `migration` - Migrate Table Layout Changes

Detects incremental models whose table layout changed between the reference and target
state (partitioning, clustering, sort or distribution keys) and moves their existing
tables onto the new layout, keeping their rows. Uses cached state from `init`.

Only **incremental** models are considered: they keep their table between runs, while
other materializations are rebuilt by dbt anyway. A model that is new on the branch has
no table yet and is skipped. The table migrated is the relation dbt resolves for the
model, including its `alias`.

```bash
dbt-ci migration --dry-run  # list the tables and the statements that would run
dbt-ci migration            # apply the changes
```

What counts as a layout change, and how it is applied, depends on the warehouse:

| Warehouse | Config compared | How the table changes |
|---|---|---|
| BigQuery | `partition_by` | Copied into a new table with the new partitioning (keeping `cluster_by`, `require_partition_filter` and `partition_expiration_days`), then swapped into place. The original is renamed to `<table>__dbt_ci_backup` and only dropped once the copy is in place, so a failed swap leaves the data in the backup. |
| Snowflake | `cluster_by` | `alter table ... cluster by (...)`, or `drop clustering key` when it was removed. In place; Snowflake reclusters in the background. |
| Redshift | `sort`, `sort_type`, `dist` | `alter table ... alter diststyle ...` and `alter sortkey (...)` / `none` / `auto`. In place; Redshift redistributes and re-sorts in the background. |
| Databricks | `partition_by`, `clustered_by`, `buckets`, `liquid_clustered_by` | Liquid clustering: `alter table ... cluster by (...)` / `none`, in place. Partitioning and bucketing are fixed when a table is created, so the table is rewritten with one atomic `create or replace table ... as select * from` itself, which keeps its Delta history; `tblproperties` from the model's config are applied again. |
| Others (Postgres, DuckDB, ...) | none | dbt has no layout config for them, so there is nothing to migrate and the command succeeds. |

- BigQuery uses its native client (the `gcp` extra). The other warehouses run the
  statements through `dbt run-operation` with the connection in your `profiles.yml`, the
  same way [`delete`](#how-dbt-ci-drops-relations) drops relations, so they need no
  extra driver. Each statement runs outside a transaction block, as some `alter table`
  forms require; Redshift needs its default `autocommit: true`.
- Every model's statements are planned before any runs. A change that can only be applied
  by rebuilding the table, such as a Redshift interleaved sort key, stops the command
  before anything is touched and names the models: a rebuild loses rows an incremental
  model can't recreate from its sources, so run `dbt run --full-refresh` yourself if that
  is safe.
- The DDL for Snowflake, Redshift and Databricks is covered by unit tests over the
  rendered SQL, and the macro that runs it by an end-to-end test on DuckDB; it has not run
  against those warehouses in dbt-ci's CI.

> **Warning:** this changes production tables. Always review the `--dry-run` output first.

`migration.dry-run` in the config file does the same as `--dry-run` for `migration` alone.
It wins over the top-level `dry-run`, and `--dry-run` on the command line wins over both:

```yaml
on:
  pull-request:
    migration:
      dry-run: true
```

**Flags:**

> Only [common options](configuration.md#common-options) apply — no command-specific flags.

---

## `review` - AI Review of Changed Models

Asks Claude to review the models and snapshots `init` found changed, the way an analytics
engineer would before approving the pull request: join fan-out, incremental logic that
misses rows, full rebuilds that could be incremental, missing partition pruning, keys
without tests. Findings are recorded for [`report`](#report---summarise-the-run), so they
show up in the job summary and the pull request comment.

```bash
pip install 'dbt-ci[ai]'
export ANTHROPIC_API_KEY=...        # or ANTHROPIC_AUTH_TOKEN, or an `ant auth login` profile

dbt-ci init ...
dbt-ci review                       # → stdout, and recorded for report
dbt-ci report --pr-comment          # → the review is a section of the comment
```

It is opt-in: nothing is sent unless you run `review`.

**What is sent.** For each changed model:

- its compiled SQL (the raw SQL if it was not compiled);
- for a modified model, the diff of its source against production;
- the config that shapes the build (materialization, incremental strategy, unique key,
  partitioning, clustering, an enforced contract);
- the names of its tests, its documented columns, and whether it has a description;
- how many models and which exposures depend on it directly;
- its recorded run time, and [why it is in the change set](#why-is-a-node-in-the-change-set).

The warehouse type is sent too, so the advice fits it. **No data from the warehouse is
sent**: no rows, no query results. Leave models out with `--exclude` (patterns matched
against the model's path).

**What comes back.** A short summary and a list of findings, each with a model, a
severity (`high`, `medium`, `low`), a category (`performance`, `correctness`, `testing`,
`materialization`, `maintainability`), what is wrong and a concrete suggestion:

```
### AI review

orders now joins customers on a condition that is always true.

- 🔴 **high** · `orders` · correctness: **Join fans out every order to every customer**
  `on true` is a cross join: each order is repeated once per customer, so `amount` sums
  will be inflated and `order_id` is no longer unique.
  *Suggestion:* Join on the customer key: ...
```

The answer is constrained to a JSON schema, so the findings are always well-formed. They
are advisory, and the report says so.

**Where it goes.** The findings are kept in the cache (`review.json`) for `report`, which
shows them after the change set in the markdown report and under `review` in
`report --format json`. `review` itself writes markdown or JSON to `--output`, or stdout.
Run `review` after `init` and before `report`; `finalize` clears it with the rest of the
cache.

**Failing the job.** By default `review` never fails the job: without the `ai` extra,
without credentials, or when the API is unreachable, it logs why, records the review as
`skipped` and exits `0`. `--fail-on high` (or `medium`, `low`) exits `1` when a finding is at
least that severe.

**Cost.** Models are sent in batches of eight. The instructions are identical for every
batch and every run, and are marked for prompt caching. `--max-models` caps how many models
are reviewed (20 by default); when a pull request changes more, the ones with the longest
recorded run time are kept. A pull request that changes ten models typically costs a few
tens of cents with `claude-opus-5-5`, and less with `claude-sonnet-5-5` or
`claude-haiku-5-5`. The tokens used are logged after each review.

**Flags:**

| Flag | Env Var | Default | Description |
|------|---------|---------|-------------|
| `--model` | `DBT_REVIEW_MODEL` | `claude-opus-5-5` | Claude model that reviews the changes |
| `--effort` | `DBT_REVIEW_EFFORT` | `medium` | `low`, `medium`, `high`, `xhigh` or `max`: how hard the model thinks about each batch |
| `--max-models` | `DBT_REVIEW_MAX_MODELS` | `20` | Review at most this many changed models, keeping the slowest |
| `--exclude` | `DBT_REVIEW_EXCLUDE` | | Leave out models whose path matches this pattern, e.g. `models/legacy/*`. Repeatable |
| `--instructions` | `DBT_REVIEW_INSTRUCTIONS` | | Extra guidance for the reviewer, such as your team's conventions |
| `--fail-on` | `DBT_REVIEW_FAIL_ON` | `never` | Exit `1` on a finding at least this severe: `high`, `medium`, `low` or `never` |
| `--output`, `-o` | `DBT_REVIEW_OUTPUT` | stdout | Where to write the review |
| `--format`, `-F` | `DBT_REVIEW_FORMAT` | `markdown` | `markdown` or `json` |
| `--dry-run` | `DBT_DRY_RUN` | `false` | List the models that would be sent, without calling Claude (`review.dry-run` in the config file) |

In `dbt-ci.config.yaml` they live under `review:`, and like every section they can be set
per CI event, for example to fail only pull requests on high-severity findings:

```yaml
review:
  model: claude-opus-5-5
  max-models: 15
  exclude: [models/legacy/*]
  instructions: |
    We run on BigQuery. Facts are incremental with insert_overwrite on a `day` partition.
    Every model's primary key must have unique and not_null tests.

on:
  pull-request:
    review:
      fail-on: high
```

> All [common options](configuration.md#common-options) also apply.

---

## `report` - Summarise the Run

Renders the change set detected by `init` and the status of every command that has run
so far. In GitHub Actions the report is appended to the job summary automatically, so no
workflow wiring is needed beyond calling it. Each command's entry ends as `completed` or
`failed` however it exits, including dry runs and runs with nothing to do.

```bash
dbt-ci report                       # → $GITHUB_STEP_SUMMARY, or stdout locally
dbt-ci report --output report.md    # → a file
dbt-ci report --format json         # → machine-readable
dbt-ci report --pr-comment          # → also posted as a comment on the pull request
```

The report covers:

- **What the run was for** — one line with the branch and the base branch it merges into,
  the commit, the pull request number, the CI system and event, and a link to the CI run,
  e.g. `` `feature/x` → `main` · commit `1a2b3c4` · PR #42 · GitHub Actions pull-request (run) ``.
  `init` records it, so see [Git context](#git-context) for where each value comes from.
- **Change counts and node names**, grouped as modified / new / deleted, each with
  [the reason it is in the change set](#why-is-a-node-in-the-change-set). Long lists fold
  into a collapsible block.
- **Exposure impact** — the exposures downstream of the change set, including those
  downstream of *deleted* nodes, which is usually the case worth catching.
- **AI review** — the findings of [`review`](#review---ai-review-of-changed-models), when
  it ran in this job.
- **Run time** — how many nodes `run` built and the dbt run time they took, compared
  with the recorded run time of the nodes it left out (see [Run time](#run-time)).
- **Command status and duration** for each of `init`, `run`, `delete`, `ephemeral` and
  `migration` that has run.

### Git context

`init` records the context of the run under `git` in its `report.json` entry, and
`report --format json` repeats it as a top-level `git` key:

```json
{
  "provider": "GitHub Actions",
  "repository": "acme/analytics",
  "event": "pull-request",
  "branch": "feature/new-model",
  "base_branch": "main",
  "commit": "1a2b3c4d...",
  "pull_request": 42,
  "run_url": "https://github.com/acme/analytics/actions/runs/987"
}
```

| Key | Where it comes from |
|-----|---------------------|
| `provider` | The CI system: GitHub Actions, GitLab CI, Azure Pipelines, Bitbucket Pipelines, CircleCI, Buildkite or Jenkins; `null` locally |
| `repository` | `GITHUB_REPOSITORY`, `CI_PROJECT_PATH`, `BUILD_REPOSITORY_NAME`, `BITBUCKET_REPO_FULL_NAME`, `CIRCLE_PROJECT_USERNAME`/`CIRCLE_PROJECT_REPONAME` or `BUILDKITE_REPO` |
| `event` | The event the config's [`on:` blocks](configuration.md#settings-per-ci-event) were resolved for, or `--event`, or the one detected from CI: `pull-request`, `push`, `schedule` or `null` |
| `branch` | The pull request's source branch, or the branch CI built, else the branch git has checked out (the same as `{branch}` in `finalize --artifacts-uri`) |
| `base_branch` | `--base-ref`, else the branch the pull request merges into (`GITHUB_BASE_REF`, `CI_MERGE_REQUEST_TARGET_BRANCH_NAME`, `SYSTEM_PULLREQUEST_TARGETBRANCH`, `BITBUCKET_PR_DESTINATION_BRANCH`, `BUILDKITE_PULL_REQUEST_BASE_BRANCH`, `CHANGE_TARGET`) |
| `commit` | The checked-out commit; on a GitHub pull request, the pull request's head rather than the merge commit GitHub tests |
| `pull_request` | The pull or merge request number (the same as `{pr}`) |
| `run_url` | A link to the CI run, where the CI system says where it is |

A value dbt-ci cannot tell is `null` and left out of the report line. Reading the context
never fails `init`.

**Flags:**

| Flag | Aliases | Env Var(s) | Default | Description |
|------|---------|-----------|---------|-------------|
| `--output` | `-o` | `DBT_REPORT_OUTPUT` | `$GITHUB_STEP_SUMMARY` or stdout | Where to write the report |
| `--format` | `-F` | `DBT_REPORT_FORMAT` | `markdown` | `markdown` or `json` |
| `--pr-comment` / `--no-pr-comment` | | `DBT_NOTIFICATIONS_PR_COMMENT` | `false` | Also post the report as a comment on the GitHub pull request (`notifications.pr-comment` in the config file) |

> All [common options](configuration.md#common-options) also apply.

### Run time

After each dbt command, `run` reads dbt's `run_results.json` and keeps every node's
execution time. When `finalize` uploads the manifest, it merges those times into
`<artifacts-uri>/run_times.json`, and `init` downloads that file from next to the state
(`--state-uri`, or a `run_times.json` in the `--state` directory). The report then shows
what this run skipped:

```
### Run time

Built **4** node(s) in **1m 12s** of dbt run time.
The **308** other node(s) with a recorded run time took about **37m 40s** when they last
ran, so this run skipped about **97%** of the run time of a full build.
```

- Run time is the sum of each node's execution time as dbt reports it, not wall-clock
  time. With several threads a build finishes sooner, but the warehouse still does the
  work, so the sum tracks cost better than the job's duration does.
- A node's recorded time is from the last deploy that built it. Deploys that only build
  what changed keep the other nodes' earlier times, so one full build seeds the file.
- Nodes no longer in the project are not counted. Without recorded times the section
  shows only this run's time, and a dry run (which builds nothing) has no section.
- `--format json` includes the times under `run_times`.

### Posting the report as a PR comment

With `--pr-comment` (or `notifications.pr-comment: true`), `report` also posts the
markdown report as a comment on the pull request. dbt-ci owns a single comment per pull
request and edits it on every later run instead of adding new ones. The comment is always
markdown, even with `--format json`.

The step needs a token that can write pull request comments:

```yaml
permissions:
  pull-requests: write

steps:
  - run: dbt-ci report --pr-comment
    env:
      GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

The pull request is detected from the GitHub Actions event, and GitHub Enterprise works
through `GITHUB_API_URL`. Posting the comment never fails the job: on a run that is not
for a pull request, without a token, or when GitHub rejects the request (pull requests
from forks get a read-only token), `report` logs why and carries on. Reports longer than
GitHub's 65,536-character comment limit are cut, with a note pointing to the job summary.

---

## `config` - Generate a Config File

Writes a commented `dbt-ci.config.yaml` skeleton with the common options pre-filled, so
you don't have to memorise every flag. See [Configuration File](configuration.md#configuration-file).

```bash
dbt-ci config                          # create ./dbt-ci.config.yaml
dbt-ci config --output dbt/dbt-ci.config.yaml
dbt-ci config --force                  # overwrite an existing file
```

**Flags:**

| Flag | Aliases | Default | Description |
|------|---------|---------|-------------|
| `--output` | `-o` | `dbt-ci.config.yaml` | Destination path for the generated file |
| `--force` | `-f` | `false` | Overwrite the file if it already exists |

> This command does not take the [common options](configuration.md#common-options).

### `config show` - Show resolved settings

Prints the settings a command would run with and where each one came from: the command
line, the selected [profile](configuration.md#profiles), the top level of the config
file, an environment variable, or [what `init` recorded](configuration.md#settings-inherited-from-init).
Pass the command and its flags exactly as you would run them. Nothing is executed.

```bash
dbt-ci config show                          # init, the default
dbt-ci config show init --profile action
dbt-ci config show run --mode models
dbt-ci config show ephemeral destroy
```

```
Command:     dbt-ci init
Config file: dbt-ci.config.yaml
Profile:     action (command line)

init options
OPTION                 VALUE                         SOURCE
--comparison-strategy  dbt                           profile 'action'
--reference-target     production                    config file
--state-uri            gs://my-bucket/manifest.json  config file

Common options
OPTION                 VALUE                         SOURCE
--defer                true                          profile 'action'
--log-level            DEBUG                         environment (DBT_LOG_LEVEL)
--slack-webhook        ***                           config file
--target               ci                            profile 'action'

Defaults are hidden; pass --all to list every option.
```

Secrets such as webhooks are masked. Its own flags go before the command:

| Flag | Default | Description |
|------|---------|-------------|
| `--all` | `false` | Also list options left at their default or unset |
| `--json` | `false` | Print the result as JSON, e.g. for a CI step to check |

> **Tip:** with an [`on:` block](configuration.md#settings-per-ci-event) in the config
> file, add `--event push` or `--event pull-request` to preview locally what a deploy or a
> pull request would run with, before pushing anything:
> `dbt-ci config show finalize --event push`. The output names the event, and values that
> came from its block show a source such as `event 'push'`.

---

## `finalize` - Finalize State

Run after `run`, `delete`, or `ephemeral` to upload artifacts and clean up the local cache for the next CI run.

```bash
dbt-ci finalize
dbt-ci finalize --artifacts-uri s3://my-bucket/dbt-artifacts/
dbt-ci finalize --artifacts-uri gs://my-bucket/dbt-ci-prs/{pr}/
```

**Flags:**

| Flag | Aliases | Env Var(s) | Default | Description |
|------|---------|-----------|---------|-------------|
| `--artifacts-uri` | | `DBT_ARTIFACTS_URI`, `ARTIFACTS_URI` | `None` | Object storage URI for uploading run artifacts such as the updated `manifest.json` (e.g. `s3://bucket/dbt-artifacts/`). `{pr}` and `{branch}` are filled in for the run, see [A folder per pull request](#a-folder-per-pull-request) |
| `--files` | | `DBT_FINALIZE_FILES` | `manifest` | Which artifacts to upload (repeatable): `manifest`, `cache`, `log` |
| `--force-manifest` | | `DBT_FINALIZE_FORCE_MANIFEST` | `false` | Replace the published `manifest.json` even when it was built from a newer commit than this run's, e.g. to roll back, or publish from a pull request to the production state location (`finalize.force-manifest` in the config file). See [Deploys finishing out of order](#deploys-finishing-out-of-order) and [Pull requests and the production state](#pull-requests-and-the-production-state) |
| `--clean-ephemeral` | `--destroy-ephemeral` | `DBT_CLEAN_EPHEMERAL`, `DBT_DESTROY_EPHEMERAL` | `false` | **Deprecated — use [`ephemeral destroy`](#ephemeral-destroy).** Drop the datasets that `ephemeral` cloned into, the same way `ephemeral destroy` does |

Next to `<artifacts-uri>/manifest.json`, `finalize` keeps a copy for the commit it ran on at
`<artifacts-uri>/<commit>/manifest.json` (the commit comes from git, or `GITHUB_SHA` /
`CI_COMMIT_SHA` / `BUILDKITE_COMMIT` / `CIRCLE_SHA1`). Pull requests use these to
[compare against their merge base](#comparing-against-the-merge-base) without compiling it.
A bucket lifecycle rule can expire old copies.

With the manifest, `finalize` also merges the node run times `run` measured into
`<artifacts-uri>/run_times.json`, for the report's [run time](#run-time) section.

Uploaded artifacts land at `<artifacts-uri>/manifest.json`, `<artifacts-uri>/cache.json`
and `<artifacts-uri>/logs.txt` respectively (a trailing `/` on the URI is ignored).
With `--dry-run`, nothing is uploaded, the cache is kept, and `--clean-ephemeral` only
lists the datasets it would drop. `log` uploads the run log that dbt-ci writes
to `<cache dir>/dbt-ci.log`.

`finalize`'s entry in `report.json` records what it uploaded: the resolved `artifacts_uri`,
the `files` asked for, every URI written in `uploaded`, and a `skipped` reason when nothing
was uploaded (no `--artifacts-uri`, no `--files`, a dry run, or a pull request that would
have published over the production state). A `manifest.json` left alone because a newer
commit is already published is simply missing from `uploaded`.

`--clean-ephemeral` runs before the upload, so a missing manifest or a failed upload
doesn't leave the CI datasets behind. If the cleanup itself fails, the artifacts are
still uploaded, the step fails, and the cache is kept so a re-run can retry the cleanup.

> **Note:** the log file always records at `DEBUG` level, including the resolved
> configuration for each command. Values whose names look sensitive (webhook, token,
> password, secret, credential, api_key) are masked before being written, so uploading
> the log does not publish your Slack webhook or credentials passed via `--docker-env`.
> This is a name-based heuristic — review your artifact bucket's access controls before
> enabling `--files log`.

### Pull requests and the production state

A pull request run must not publish its manifest where `init` reads the production state
from: later pull requests would compare against an unmerged branch. When a run is for a
pull request (see [Settings per CI event](configuration.md#settings-per-ci-event)) and
`--artifacts-uri` is the folder of `--state-uri` (as given, or as `init` recorded it),
`finalize` uploads nothing and says so. Give pull requests their own location instead:

```yaml
on:
  pull-request:
    finalize:
      artifacts-uri: gs://my-bucket/dbt-ci-prs/{pr}/
  push:
    finalize:
      artifacts-uri: gs://my-bucket/dbt-state/
```

`--force-manifest` publishes anyway.

### A folder per pull request

With one `artifacts-uri` for every pull request, each upload replaces the previous pull
request's files. Put a placeholder in it and every pull request publishes to a folder of
its own:

```yaml
on:
  pull-request:
    finalize:
      artifacts-uri: gs://my-bucket/dbt-ci-prs/{pr}/
```

| Placeholder | Replaced with |
|---|---|
| `{pr}` | The number of the pull or merge request: GitHub's event payload (`pull_request.number`), `GITHUB_REF` `refs/pull/<n>/merge`, or a merge queue's `gh-readonly-queue/<base>/pr-<n>-<sha>` branch; `CI_MERGE_REQUEST_IID` (or `CI_EXTERNAL_PULL_REQUEST_IID`) on GitLab; `SYSTEM_PULLREQUEST_PULLREQUESTNUMBER`, else `SYSTEM_PULLREQUEST_PULLREQUESTID`, on Azure Pipelines; `BITBUCKET_PR_ID`; the number at the end of `CIRCLE_PULL_REQUEST`; `BUILDKITE_PULL_REQUEST`; `CHANGE_ID` on Jenkins |
| `{branch}` | The branch the run is for: a pull request's source branch (`GITHUB_HEAD_REF`, `CI_MERGE_REQUEST_SOURCE_BRANCH_NAME`, `SYSTEM_PULLREQUEST_SOURCEBRANCH` without `refs/heads/`, `BITBUCKET_BRANCH`, `CIRCLE_BRANCH`, `BUILDKITE_BRANCH`, `CHANGE_BRANCH`), otherwise the branch that was built (`GITHUB_REF` or Azure's `BUILD_SOURCEBRANCH` without `refs/heads/`, `CI_COMMIT_BRANCH` on GitLab, `BRANCH_NAME` on Jenkins; Bitbucket, CircleCI and Buildkite use the same variable for both), otherwise the branch git has checked out (`git rev-parse --abbrev-ref HEAD`, unless HEAD is detached) |

- **`{branch}` is made safe as one folder name:** every run of characters other than
  ASCII letters, digits, `.`, `_` and `-` becomes a single `-`, and a leading or trailing
  `-` or `.` is dropped. Case is kept. `feature/DBT-12 fix` becomes `feature-DBT-12-fix`,
  so `feature/a` and `feature-a` share a folder; prefer `{pr}` when that matters.
- **A placeholder that can't be resolved fails `finalize`**, dry run or not, instead of
  uploading to a literal `{pr}` folder: `{pr}` on a run that isn't for a pull request, or
  `{branch}` with no CI branch variable and a detached HEAD. Set the URI under
  `on: pull-request:` so other runs don't use it. On a CI system not listed above, use
  its own variable instead: `${PR_NUMBER}` in the config file (read from the environment
  when the file loads), or `--artifacts-uri "gs://my-bucket/dbt-ci-prs/$PR_NUMBER/"`.
- Any other `{...}` is an error too, and so is `{sha}`: `finalize` already keeps a copy
  for each commit at `<artifacts-uri>/<commit>/manifest.json`, the layout `init` reads
  [merge-base manifests](#comparing-against-the-merge-base) from.
- `finalize` logs the resolved URI (`Resolved --artifacts-uri gs://my-bucket/dbt-ci-prs/{pr}/
  to gs://my-bucket/dbt-ci-prs/42/`), and `--dry-run` shows where the files would go.
  The [production state guard](#pull-requests-and-the-production-state) compares the
  resolved URI with the state folder.
- Placeholders work in `--artifacts-uri` only. `init --state-uri` is the production
  state, the same for every run, and refuses `{pr}` and `{branch}` rather than read a
  folder literally named `{pr}`.

Pull request folders pile up, one per pull request. Keep them under their own prefix,
apart from the state, and let a bucket lifecycle rule expire them; `init` never reads
them, so deleting one costs nothing but its history. For example, 30 days after upload:

```bash
# GCS
cat > lifecycle.json <<'JSON'
{"rule": [{"action": {"type": "Delete"},
           "condition": {"age": 30, "matchesPrefix": ["dbt-ci-prs/"]}}]}
JSON
gcloud storage buckets update gs://my-bucket --lifecycle-file=lifecycle.json

# S3
aws s3api put-bucket-lifecycle-configuration --bucket my-bucket --lifecycle-configuration \
  '{"Rules": [{"ID": "expire-dbt-ci-prs", "Status": "Enabled",
     "Filter": {"Prefix": "dbt-ci-prs/"}, "Expiration": {"Days": 30}}]}'
```

The age counts from each object's upload, so a pull request that is still being pushed
to keeps a fresh `manifest.json`. Both commands replace the bucket's existing lifecycle
rules, so merge in any you already have.

### Deploys finishing out of order

Two deploys can finish in a different order than they started: a queued deploy of an
older commit ends after the deploy of a newer one, or someone re-runs an old deploy job.
Uploading last would put the older state back as `manifest.json`, and the next pull
requests would compare against it.

So next to `manifest.json`, `finalize` records the commit it was built from in
`<artifacts-uri>/manifest.commit.json`, and before replacing the manifest it checks that
the published one isn't from a newer commit:

- git decides when it can: when the published commit comes after this run's in the
  history, the published manifest is kept. A commit missing from a shallow clone is
  fetched first.
- When git can't tell (the commits diverged, or the fetch failed), the commit times decide.
- When there is no record yet, or this run's commit is unknown, the manifest is uploaded
  as before.

A skipped upload is not an error: `finalize` logs which commit is published and still
keeps this run's per-commit copy. To publish an older manifest on purpose, e.g. to roll
back, pass `--force-manifest`.

The check runs just before the upload, so two deploys finishing at the same moment can
still race. Run deploys one at a time, e.g. with a GitHub Actions `concurrency` group:

```yaml
jobs:
  deploy:
    concurrency:
      group: dbt-deploy
      cancel-in-progress: false   # queue deploys instead of cancelling them
```

> All [common options](configuration.md#common-options) also apply.
