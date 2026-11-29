# Agent context — cl-keeper

Changelog Keeper (`clk`) checks and rewrites changelog files in the
[keep-a-changelog](https://keepachangelog.com/) format. It ships as a PyPI
package, as Nuitka binaries, as a GitHub Action (`action.yaml`) and as
pre-commit hooks (`.pre-commit-hooks.yaml`).

The code is in `cl_keeper/`: `parse.py` turns the markdown tree into sections,
`check.py` reports issues, `fix.py` rewrites the tree, `render.py` renders it
back, and `app.py` holds the CLI. `fix` and `bump` must not lose or move content
they don't manage.

## Tooling

- Python 3.14 for development (pinned in `.python-version`), 3.12 and newer
  supported.
- Dependencies are managed with `uv add` / `uv sync`. If you edit them by hand,
  pin exact versions and run `uv lock`.
- Tests run under `tox` (with `tox-uv`), envs are in `tox.toml`: `3.14`, `3.13`,
  `3.12`, `lint`, `type`, `type-runtime` (`cl_keeper/` against runtime
  dependencies alone), and `coverage-clean` / `coverage-combine`.
- `poe` wraps the common commands, see `poe_tasks.toml`.
- Linting is done by `prek`, types are checked by `ty`.

## Common commands

```sh
uv sync                  # install the dev environment
uv run prek install      # run hooks on every commit
uv run poe lint          # ruff and hygiene hooks
uv run poe type          # ty
uv run poe test          # tests on Python 3.14 with coverage
uv run poe test-all      # lint, types and the full Python matrix
uv run poe test -k test_bump -v   # extra args go to pytest
uv run poe doc           # build documentation
```

`prek` skips untracked files, track them first with `git add -N`.

## Configs

- `pyproject.toml`: main Python config, including ruff, ty and coverage;
- `ruff.base.toml`: shared ruff policy, add project rules to `pyproject.toml`
  instead of editing it;
- `pytest.toml`: pytest options, pytest ignores `[tool.pytest]`;
- `renovate.json`: dependency updates, including `uv.lock`;
- `.github/workflows/`: CI and releases.

## Releases

Releases are made by pushing a `v*` tag, `.github/workflows/release.yaml`
builds and publishes the package and binaries. The version comes from the git
tag through `setuptools_scm`, and `cl_keeper.__version__` reads it from the
installed package metadata.

## Conventions

- Add user-visible changes to the `Unreleased` section of `CHANGELOG.md`.
- Expected outputs of `data_regression` tests live in `test/test_check/` and
  `test/test_parse/`; review their diffs after regenerating them.
- Don't bypass hooks with `--no-verify`, CI runs the same checks.
- Plans and research documents go to `docs/plans/` and `docs/research/`.
