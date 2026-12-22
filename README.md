# AI Test Harness

Independent evaluation for agents, RAG systems, chatbots and LLM-backed APIs.
Project priorities and development standards are maintained in [AGENTS.md](AGENTS.md).

## Development

Use a permanent checkout (the primary workspace is
`~/Developer/ai-test-harness-dev`). From its root, provision dependencies with uv
and the Python version selected by `.python-version`:

```sh
uv sync --locked --no-install-project
```

This includes the development group from `uv.lock` without building/installing
the project. Dependency provisioning may need downloads; add `--offline` when all
required dependencies are cached. Routine checks use the existing local `.venv`
without synchronizing or changing dependencies. `PYTHONPATH=src` selects this
checkout's source without requiring an installed package:

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q --ignore=tests/test_canary_controller.py
.venv/bin/ruff check src tests examples
.venv/bin/ruff format --check src tests examples
PYTHONPATH=src .venv/bin/mypy src
```

The regression command retains the historical exclusion of
`tests/test_canary_controller.py`, which starts a local listening server. Exercise
that module separately as integration testing in an environment that permits
loopback listening and has the required application dependencies. Other optional
application/SDK integration tests also require their explicit opt-ins and supported
environments. Report exclusions and skips; they are not passing results. These
integration tests use synthetic provider responses, not live AI calls.

Choose relevant test files/checks according to the change; see AGENTS.md for
verification and review requirements. Default tests are offline and deterministic.
Live integrations and Study execution require separate explicit approval and
their applicable controls.

See [test taxonomy, suites and reporting](docs/test-taxonomy-and-suites.md) for
descriptor authoring, validation, fingerprints, suite execution, grouped evidence
and qualified comparisons. The [offline example](examples/taxonomy_suites.py)
requires an explicit output directory and uses only deterministic fakes.

## GitHub Actions

[Harness CI](.github/workflows/harness.yml) uses the repository's
`.python-version` and `uv.lock`. Every run checks lint and types, runs offline
tests, then builds a wheel and imports the runner from the installed package.

| Trigger | Test coverage | Delivery |
| --- | --- | --- |
| Pull request into `main` | Critical harness and security tests plus added or changed `tests/**/test_*.py` modules. Ruff also checks formatting on changed Python files. | Check results on the PR |
| Push to `main` | Maintained offline regression | Downloadable wheel in the run's artifacts for seven days |
| Manual run | Maintained offline regression on the selected ref | Check results only |

PR checks stay in one job with a 75-minute limit. On pushes to `main`
and manual runs, lint and type checks run first. Two jobs then run in
parallel, each with a 105-minute limit and its own 20 slowest pytest phases.
One runs the top-level `tests/test_canary*.py` modules except the loopback
controller. The other runs everything else in the maintained suite.
Both jobs finish even if one fails. Packaging requires both to pass.

For broader checks before merging, select **Actions → Harness CI → Run workflow**
and choose the feature branch. Open the pytest step for failures and skip reasons.
The loopback controller exclusion and opt-in integrations described above apply
to every run. Pytest receives a clean environment without provider credentials
or integration flags. Dependency setup requires network access.

The workflow never invokes a live evaluation, publishes to a package registry
or deploys a service. Human review and independent QA still apply.
