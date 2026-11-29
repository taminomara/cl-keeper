# Contributing to Changelog Keeper

## Set up your environment

We use [`uv`] and [`poe`] to run tasks, but it is possible to use pure pip as well.

[`uv`]: https://docs.astral.sh/uv/
[`poe`]: https://poethepoet.natn.io/index.html

### Using pip

1. Create a virtual environment with python `3.13` or newer
   (some of dev tools don't work with older pythons).

2. Make sure your pip is up to date:

   ```shell
   pip install -U pip
   ```

3. Install Changelog Keeper in development mode, and install dev dependencies:

   ```shell
   pip install -e . --group dev
   ```

4. Install pre-commit hooks:

   ```shell
   prek install
   ```

When using pip, drop `uv run` from the commands below.

### Using uv

1. Sync your virtual environment:

   ```shell
   uv sync
   ```

2. Install pre-commit hooks:

   ```shell
   uv run prek install
   ```


## Run commands

We use `poe` for most of the tasks:

```shell
uv run poe lint      # Lint and fix code style.
uv run poe type      # Check types.
uv run poe test      # Run tests.
uv run poe test-all  # Lint, check types, and run tests for all pythons.
```

Extra arguments of `test` and `test-all` go to pytest:

```shell
uv run poe test -k test_bump -v
```

You can see all commands in `poe`'s help:

```shell
uv run poe --help
```


## Build docs

Use `poe` commands:

```shell
uv run poe doc        # Build HTML.
uv run poe doc-watch  # Run sphinx-autobuild.
```


## Dependencies

Dependencies are updated by [Renovate](https://docs.renovatebot.com/),
see `renovate.json`. After changing dependencies by hand, run `uv lock`:
CI fails if `uv.lock` is out of date.


## Release process

Releases are made by pushing a `v*` tag:

```shell
uv run poe release auto  # Bump the changelog, commit and tag.
git push --atomic origin main v<version>
```
