import datetime
import json
import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

# Settings that would make the CLI behave differently from a plain terminal session.
_STRIPPED_ENV = {
    "CI",
    "GITHUB_ACTIONS",
    "NO_COLOR",
    "FORCE_COLOR",
    "EDITOR",
    "VISUAL",
    "PRE_COMMIT_REMOTE_BRANCH",
}

NO_REPO_CONFIG = """
check_repo_tags: false
add_release_link: false
"""

LINK_TEMPLATES_CONFIG = """
check_repo_tags: false
release_link_template: "https://example.com/{prev_tag}..{tag}"
release_link_template_last: "https://example.com/{prev_tag}..HEAD"
release_link_template_first: "https://example.com/{tag}"
"""


def _dedent(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


class Project:
    def __init__(self, root: pathlib.Path, env: dict[str, str]):
        self.root = root
        self.env = env

    def write(self, name: str, text: str):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_dedent(text), encoding="utf-8")

    def read(self, name: str = "CHANGELOG.md") -> str:
        return (self.root / name).read_text(encoding="utf-8")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def commit(self, *tags: str, date: str = "2025-01-01T12:00:00"):
        env = {**self.env, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        subprocess.run(
            ["git", "add", "-A"],
            cwd=self.root,
            env=env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "commit", "--allow-empty", "-qm", f"commit at {date}"],
            cwd=self.root,
            env=env,
            check=True,
            capture_output=True,
        )
        for tag in tags:
            self.git("tag", tag)

    def run(
        self, *args: str, input: str | None = None, cwd: pathlib.Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "cl_keeper", *args],
            check=False,
            cwd=cwd or self.root,
            env=self.env,
            input=input,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )


def _make_env(tmp_path: pathlib.Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in _STRIPPED_ENV and not k.startswith(("GIT_", "YUIO_"))
    }
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "[user]\n"
        "    name = Test\n"
        "    email = test@example.com\n"
        "[init]\n"
        "    defaultBranch = main\n"
        "[commit]\n"
        "    gpgSign = false\n"
        "[tag]\n"
        "    gpgSign = false\n"
    )
    env.update(
        GIT_CONFIG_GLOBAL=str(gitconfig),
        GIT_CONFIG_NOSYSTEM="1",
        COLUMNS="200",
        PYTHONUTF8="1",
    )
    return env


@pytest.fixture
def project(tmp_path: pathlib.Path) -> Project:
    root = tmp_path / "project"
    root.mkdir()
    project = Project(root, _make_env(tmp_path))
    project.git("init", "-q")
    project.write(".cl-keeper.yaml", NO_REPO_CONFIG)
    return project


@pytest.fixture
def no_repo(tmp_path: pathlib.Path) -> Project:
    root = tmp_path / "no-repo"
    root.mkdir()
    return Project(root, _make_env(tmp_path))


TODAY = datetime.date.today().isoformat()


# --- clk check ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("changelog", "flags", "expected_code"),
    [
        pytest.param(
            """
            # Changelog

            ## Unreleased

            ## 1.0.0 - 2025-01-01

            ### Added

            - Feature.
            """,
            [],
            0,
            id="clean",
        ),
        pytest.param(
            """
            # Changelog

            ## Unreleased

            ## 1.0.0 - 2025-01-01

            - Feature.
            """,
            [],
            0,
            id="warnings_only",
        ),
        pytest.param(
            """
            # Changelog

            ## Unreleased

            ## 1.0.0 - 2025-01-01

            - Feature.
            """,
            ["--strict"],
            3,
            id="warnings_only_strict",
        ),
        pytest.param(
            """
            # Changelog

            ## 1.0.0 - 2025-01-01

            ### Added

            - Feature.

            ## 1.0.0 - 2025-01-01

            ### Added

            - Feature.
            """,
            [],
            3,
            id="errors",
        ),
    ],
)
def test_check_exit_code(project: Project, changelog, flags, expected_code):
    project.write("CHANGELOG.md", changelog)
    result = project.run(*flags, "check")
    assert result.returncode == expected_code, result.stderr
    assert "Traceback" not in result.stderr


def test_check_reads_stdin(project: Project):
    changelog = _dedent(
        """
        # Changelog

        ## 1.0.0 - 2025-01-01

        ### Added

        - Feature.

        ## 1.0.0 - 2025-01-01

        ### Added

        - Feature.
        """
    )
    result = project.run("-i", "-", "-m", "check", input=changelog)
    assert result.returncode == 3
    assert result.stdout.startswith("STDIN:")
    assert ":ERROR:DuplicateReleases:" in result.stdout


def test_check_machine_readable_has_no_markup(project: Project):
    project.write(".cl-keeper.yaml", LINK_TEMPLATES_CONFIG)
    project.write(
        "CHANGELOG.md",
        """
        # Changelog

        ## [Unreleased]

        ## [1.0.0] - 2025-01-01

        ### Added

        - Feature.

        [1.0.0]: https://wrong.example.com
        [unreleased]: https://example.com/v1.0.0..HEAD
        """,
    )
    result = project.run("-m", "check")
    lines = result.stdout.splitlines()
    assert lines, result.stderr
    for line in lines:
        assert "<c " not in line
        assert "</c>" not in line
    assert any("https://example.com/v1.0.0" in line for line in lines)


def test_check_strict_keeps_disabled_issues_disabled(project: Project):
    project.write(
        ".cl-keeper.yaml",
        NO_REPO_CONFIG
        + """
severity:
  ReleaseHasNoChangeCategories: none
""",
    )
    project.write(
        "CHANGELOG.md",
        """
        # Changelog

        ## Unreleased

        ## 1.0.0 - 2025-01-01

        - Feature.
        """,
    )
    result = project.run("--strict", "-m", "check")
    assert result.stdout == ""
    assert result.returncode == 0


def test_check_outside_git_repo(no_repo: Project):
    no_repo.write(".cl-keeper.yaml", "add_release_link: false\n")
    no_repo.write("CHANGELOG.md", "# Changelog\n\n## Unreleased\n")
    result = no_repo.run("check")
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    message = " ".join(result.stderr.split())
    assert "not a git repository" in message
    assert "check_repo_tags" in message


# --- clk fix -----------------------------------------------------------------


UNSORTED_CHANGELOG = """
## 1.0.0 - 2025-01-01

### Fixed

- Bug.

### Added

- Feature.

## Unreleased
"""

SORTED_CHANGELOG = """
# Changelog

## Unreleased

## 1.0.0 - 2025-01-01

### Added

- Feature.

### Fixed

- Bug.
"""


def test_fix_dry_run_then_fix_then_idempotent(project: Project):
    project.write("CHANGELOG.md", UNSORTED_CHANGELOG)

    result = project.run("fix", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert project.read() == _dedent(UNSORTED_CHANGELOG)
    assert "CHANGELOG.md:before" in result.stdout
    assert "CHANGELOG.md:after" in result.stdout

    result = project.run("fix")
    assert result.returncode == 0, result.stderr
    assert project.read() == _dedent(SORTED_CHANGELOG)

    result = project.run("fix")
    assert result.returncode == 0, result.stderr
    assert project.read() == _dedent(SORTED_CHANGELOG)
    assert "No issues detected" in result.stderr


def test_fix_fails_on_unfixable_errors(project: Project):
    changelog = """
    # Changelog

    ## Unreleased

    ## 1.0.0 - 2025-01-01

    ### Added

    - Feature.

    ## 1.0.0 - 2025-01-01

    ### Added

    - Feature.
    """
    project.write("CHANGELOG.md", changelog)
    result = project.run("fix")
    assert result.returncode == 3
    assert "Unfixed issues" in result.stderr
    assert "DuplicateReleases" in result.stderr


@pytest.mark.parametrize(
    "changelog",
    [
        pytest.param(SORTED_CHANGELOG, id="clean"),
        pytest.param(UNSORTED_CHANGELOG, id="unclean"),
    ],
)
def test_fix_stdin_always_prints_result(project: Project, changelog):
    result = project.run("-i", "-", "fix", input=_dedent(changelog))
    assert result.returncode == 0, result.stderr
    assert result.stdout == _dedent(SORTED_CHANGELOG)


def test_fix_byte_order_mark(project: Project):
    (project.root / "CHANGELOG.md").write_bytes(
        b"\xef\xbb\xbf" + _dedent(SORTED_CHANGELOG).encode()
    )
    result = project.run("-m", "check")
    assert result.stdout == ""
    result = project.run("fix")
    assert result.returncode == 0, result.stderr
    assert project.read().count("# Changelog") == 1


# --- config ------------------------------------------------------------------

# Under semver, `1.0.0b1` is an invalid version, under python it's valid.
PYTHON_ONLY_CHANGELOG = """
# Changelog

## Unreleased

## 1.0.0b1 - 2025-01-01

### Added

- Feature.
"""


def _is_python_format(result: subprocess.CompletedProcess[str]) -> bool:
    assert "Traceback" not in result.stderr, result.stderr
    return "InvalidVersion" not in result.stdout


@pytest.mark.parametrize(
    ("files", "is_python"),
    [
        pytest.param(
            {".cl-keeper.yaml": NO_REPO_CONFIG + "version_format: python\n"},
            True,
            id="yaml",
        ),
        pytest.param(
            {".cl-keeper.yml": NO_REPO_CONFIG + "version_format: python\n"},
            True,
            id="yml",
        ),
        pytest.param(
            {
                ".cl-keeper.toml": "check_repo_tags = false\n"
                "add_release_link = false\n"
                'version_format = "python"\n'
            },
            True,
            id="toml",
        ),
        pytest.param(
            {
                "pyproject.toml": "[tool.cl_keeper]\n"
                "check_repo_tags = false\n"
                "add_release_link = false\n"
            },
            True,
            id="pyproject_preset",
        ),
        pytest.param(
            {
                "pyproject.toml": "[tool.cl_keeper]\n"
                "check_repo_tags = false\n"
                "add_release_link = false\n"
                'version_format = "semver"\n'
            },
            False,
            id="pyproject_override",
        ),
        pytest.param(
            {".cl-keeper.yaml": NO_REPO_CONFIG},
            False,
            id="default",
        ),
    ],
)
def test_config_discovery(project: Project, files, is_python):
    (project.root / ".cl-keeper.yaml").unlink()
    for name, content in files.items():
        project.write(name, content)
    project.write("CHANGELOG.md", PYTHON_ONLY_CHANGELOG)
    assert _is_python_format(project.run("-m", "check")) == is_python


def test_config_in_parent_directory(project: Project):
    project.write(".cl-keeper.yaml", NO_REPO_CONFIG + "version_format: python\n")
    project.write("CHANGELOG.md", PYTHON_ONLY_CHANGELOG)
    (project.root / "sub").mkdir()
    result = project.run("-m", "check", cwd=project.root / "sub")
    assert _is_python_format(result)


def test_config_command_line_overrides_file(project: Project):
    project.write(".cl-keeper.yaml", NO_REPO_CONFIG + "version_format: python\n")
    project.write("CHANGELOG.md", PYTHON_ONLY_CHANGELOG)
    result = project.run("--cfg-version-format", "semver", "-m", "check")
    assert not _is_python_format(result)


def test_config_command_line_overrides_pyproject_preset(project: Project):
    (project.root / ".cl-keeper.yaml").unlink()
    project.write(
        "pyproject.toml",
        "[tool.cl_keeper]\ncheck_repo_tags = false\nadd_release_link = false\n",
    )
    project.write("CHANGELOG.md", PYTHON_ONLY_CHANGELOG)
    result = project.run("--cfg-version-format", "semver", "-m", "check")
    assert not _is_python_format(result)


def test_config_errors(project: Project):
    project.write(".cl-keeper.yml", NO_REPO_CONFIG)
    project.write("CHANGELOG.md", SORTED_CHANGELOG)
    result = project.run("check")
    assert result.returncode != 0
    assert "Traceback" not in result.stderr

    (project.root / ".cl-keeper.yml").unlink()
    result = project.run("-c", "missing.yaml", "check")
    assert result.returncode != 0
    assert "Traceback" not in result.stderr


# --- clk bump ----------------------------------------------------------------


BUMP_CHANGELOG = """
# Changelog

## [Unreleased]

### Added

- New feature.

## [1.0.0] - 2025-01-01

### Added

- Feature.

[1.0.0]: https://example.com/v1.0.0
[unreleased]: https://example.com/v1.0.0..HEAD
"""


@pytest.mark.parametrize(
    ("args", "version"),
    [
        pytest.param(["1.2.0"], "1.2.0", id="explicit"),
        pytest.param(["v1.2.0"], "1.2.0", id="explicit_prefixed"),
        pytest.param(["major"], "2.0.0", id="major"),
        pytest.param(["minor"], "1.1.0", id="minor"),
        pytest.param(["patch"], "1.0.1", id="patch"),
        pytest.param(["auto"], "1.1.0", id="auto"),
        pytest.param(["minor", "--beta"], "1.1.0-beta0", id="beta"),
        pytest.param(["minor", "--rc"], "1.1.0-rc0", id="rc"),
    ],
)
def test_bump(project: Project, args, version):
    project.write(".cl-keeper.yaml", LINK_TEMPLATES_CONFIG)
    project.write("CHANGELOG.md", BUMP_CHANGELOG)
    result = project.run("bump", *args)
    assert result.returncode == 0, result.stderr
    assert project.read() == _dedent(
        f"""
        # Changelog

        ## [Unreleased]

        ## [{version}] - {TODAY}

        ### Added

        - New feature.

        ## [1.0.0] - 2025-01-01

        ### Added

        - Feature.

        [1.0.0]: https://example.com/v1.0.0
        [{version}]: https://example.com/v1.0.0..v{version}
        [unreleased]: https://example.com/v{version}..HEAD
        """
    )
    assert project.run("check").returncode == 0


@pytest.mark.parametrize(
    ("config", "heading", "expected"),
    [
        pytest.param(
            NO_REPO_CONFIG,
            "## Unreleased <!-- next -->",
            "## Unreleased <!-- next -->",
            id="comment",
        ),
        pytest.param(
            NO_REPO_CONFIG,
            '## <a name="next"></a>Unreleased',
            '## <a name="next"></a>Unreleased',
            id="anchor",
        ),
        pytest.param(
            LINK_TEMPLATES_CONFIG,
            "## Unreleased <!-- next -->",
            "## [Unreleased] <!-- next -->",
            id="comment_and_new_link",
        ),
        pytest.param(
            LINK_TEMPLATES_CONFIG,
            "## [Unreleased](https://old.example.com) <!-- next -->",
            "## [Unreleased] <!-- next -->",
            id="comment_and_inline_link",
        ),
    ],
)
def test_bump_keeps_unreleased_heading(project: Project, config, heading, expected):
    project.write(".cl-keeper.yaml", config)
    project.write(
        "CHANGELOG.md", f"# Changelog\n\n{heading}\n\n### Added\n\n- Feature.\n"
    )
    result = project.run("bump", "1.0.0")
    assert result.returncode == 0, result.stderr
    text = project.read()
    assert text.startswith(f"# Changelog\n\n{expected}\n\n## ")
    assert f"- {TODAY}\n\n### Added\n\n- Feature.\n" in text
    if config == LINK_TEMPLATES_CONFIG:
        assert "[unreleased]: https://example.com/v1.0.0..HEAD" in text


def test_bump_updates_link_of_unreleased_heading_with_comment(project: Project):
    project.write(".cl-keeper.yaml", LINK_TEMPLATES_CONFIG)
    project.write(
        "CHANGELOG.md",
        BUMP_CHANGELOG.replace("## [Unreleased]", "## [Unreleased] <!-- next -->"),
    )
    result = project.run("bump", "1.1.0")
    assert result.returncode == 0, result.stderr
    text = project.read()
    assert "## [Unreleased] <!-- next -->\n\n## [1.1.0] - " in text
    assert "[unreleased]: https://example.com/v1.1.0..HEAD" in text
    assert "update it manually" not in result.stderr


def test_bump_warns_if_unreleased_heading_cant_be_updated(project: Project):
    project.write(".cl-keeper.yaml", LINK_TEMPLATES_CONFIG)
    heading = '## Unreleased <a name="next"></a>'
    project.write(
        "CHANGELOG.md", f"# Changelog\n\n{heading}\n\n### Added\n\n- Feature.\n"
    )
    result = project.run("bump", "1.0.0")
    assert result.returncode == 0, result.stderr
    assert project.read().startswith(f"# Changelog\n\n{heading}\n\n## [1.0.0]")
    assert "update it manually" in " ".join(result.stderr.split())


@pytest.mark.parametrize(
    ("unreleased", "version"),
    [
        pytest.param("### Fixed\n\n- Bug.", "1.0.1", id="patch"),
        pytest.param("### Added\n\n- Feature.", "1.1.0", id="minor"),
        pytest.param("### Breaking\n\n- Change.", "2.0.0", id="major"),
        pytest.param(
            "### Fixed\n\n- Bug.\n\n### Removed\n\n- Thing.", "1.1.0", id="max_wins"
        ),
    ],
)
def test_bump_auto(project: Project, unreleased, version):
    project.write(
        "CHANGELOG.md",
        f"# Changelog\n\n## Unreleased\n\n{unreleased}\n\n"
        "## 1.0.0 - 2025-01-01\n\n### Added\n\n- Feature.\n",
    )
    result = project.run("bump", "auto")
    assert result.returncode == 0, result.stderr
    assert f"## {version} - {TODAY}" in project.read()


def test_bump_without_unreleased_section(project: Project):
    project.write(
        "CHANGELOG.md",
        """
        # Changelog

        ## 1.0.0 - 2025-01-01

        ### Added

        - Feature.
        """,
    )
    result = project.run("bump", "patch")
    assert result.returncode == 0, result.stderr
    assert project.read() == _dedent(
        f"""
        # Changelog

        ## Unreleased

        ## 1.0.1 - {TODAY}

        ## 1.0.0 - 2025-01-01

        ### Added

        - Feature.
        """
    )


@pytest.mark.parametrize(
    ("config", "latest", "tags", "args", "version"),
    [
        pytest.param("", "1.0.0-rc", [], ["--rc"], "1.0.0-rc1", id="semver_rc_rc"),
        pytest.param("", "1.0.0-rc", [], ["patch"], "1.0.1", id="semver_rc_patch"),
        pytest.param(
            "version_format: python\n",
            None,
            ["v2.0"],
            ["minor"],
            "2.1.0",
            id="two_part",
        ),
        pytest.param(
            "version_format: python\n",
            None,
            ["v1.2.3.4"],
            ["patch"],
            "1.2.4",
            id="four_part",
        ),
        pytest.param("", "1.0.0", ["v1.0.0", "v1"], ["patch"], "1.0.1", id="floating"),
    ],
)
def test_bump_from_unusual_latest_version(
    project: Project, config, latest, tags, args, version
):
    project.write(
        ".cl-keeper.yaml",
        f"check_repo_tags: {'true' if tags else 'false'}\n"
        "add_release_link: false\n"
        "ignore_missing_releases_regexp: '.*'\n" + config,
    )
    changelog = "# Changelog\n\n## Unreleased\n\n### Fixed\n\n- Bug.\n"
    if latest:
        changelog += f"\n## {latest} - 2025-01-01\n\n### Added\n\n- Feature.\n"
    project.write("CHANGELOG.md", changelog)
    project.commit(*tags)
    result = project.run("bump", *args)
    assert "Traceback" not in result.stderr, result.stderr
    assert result.returncode == 0, result.stderr
    assert f"## {version} - {TODAY}" in project.read()


@pytest.mark.parametrize(
    ("config", "changelog", "args", "message"),
    [
        pytest.param(
            "",
            "## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n",
            ["1.0.0"],
            "already exists",
            id="exists",
        ),
        pytest.param(
            "",
            "## Unreleased\n\n- x\n\n## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n",
            ["auto"],
            "",
            id="auto_without_categories",
        ),
        pytest.param(
            "",
            "## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n",
            ["--beta"],
            "not a pre-release",
            id="beta_after_stable",
        ),
        pytest.param(
            "",
            "## 1.0.0-beta0 - 2025-01-01\n\n### Added\n\n- x\n",
            ["--alpha"],
            "after a beta",
            id="alpha_after_beta",
        ),
        pytest.param(
            "version_format: python\n",
            "## 1.0.0rc1 - 2025-01-01\n\n### Added\n\n- x\n",
            ["post"],
            "post-release for a pre-release",
            id="post_after_pre",
        ),
        pytest.param(
            "",
            "## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n",
            ["post"],
            "doesn't support",
            id="post_semver",
        ),
        pytest.param(
            "",
            "## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n\n"
            "## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n",
            ["patch"],
            "",
            id="changelog_errors",
        ),
    ],
)
def test_bump_refuses(project: Project, config, changelog, args, message):
    project.write(".cl-keeper.yaml", NO_REPO_CONFIG + config)
    changelog = "# Changelog\n\n" + changelog
    project.write("CHANGELOG.md", changelog)
    result = project.run("bump", *args)
    assert "Traceback" not in result.stderr, result.stderr
    assert result.returncode != 0
    assert message in result.stderr
    assert project.read() == changelog


def test_bump_commit(project: Project):
    project.write("CHANGELOG.md", "# Changelog\n\n## Unreleased\n\n### Added\n\n- x\n")
    project.commit()
    result = project.run("bump", "1.2.0", "--commit")
    assert result.returncode == 0, result.stderr
    assert project.git("log", "-1", "--format=%s").strip() == "Release 1.2.0"
    assert project.git("tag", "--points-at", "HEAD").split() == ["v1.2.0"]
    assert project.git("status", "--porcelain") == ""
    assert f"## 1.2.0 - {TODAY}" in project.git("show", "HEAD:CHANGELOG.md")


def test_bump_commit_refuses_detached_head(project: Project):
    project.write("CHANGELOG.md", "# Changelog\n\n## Unreleased\n\n### Added\n\n- x\n")
    project.commit()
    project.git("checkout", "-q", "--detach")
    before = project.read()
    result = project.run("bump", "1.2.0", "--commit")
    assert result.returncode == 1
    assert project.read() == before


# --- clk find ----------------------------------------------------------------


FIND_CHANGELOG = f"""
# Changelog

## Unreleased

### Added

- Pending.

## 1.1.0-beta0 - 2025-02-01

### Added

- Beta.

## 1.0.0 - 2025-01-01

### Added

- {"word " * 50}end.
- See [#12].

[#12]: https://example.com/12
"""

FIND_TEXT = f"### Added\n\n- {'word ' * 50}end.\n- See [#12].\n\n[#12]: https://example.com/12\n"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        pytest.param(
            "v1.0.0",
            {
                "version": "1.0.0",
                "canonizedVersion": "1.0.0",
                "tag": "v1.0.0",
                "isLatestInChangelog": False,
                "isLatestInSemanticOrder": False,
                "isLatest": False,
                "isPreRelease": False,
                "isPostRelease": False,
                "isUnreleased": False,
                "text": FIND_TEXT,
            },
            id="prefixed",
        ),
        pytest.param(
            "1.0.0",
            {
                "version": "1.0.0",
                "canonizedVersion": "1.0.0",
                "tag": "v1.0.0",
                "isLatestInChangelog": False,
                "isLatestInSemanticOrder": False,
                "isLatest": False,
                "isPreRelease": False,
                "isPostRelease": False,
                "isUnreleased": False,
                "text": FIND_TEXT,
            },
            id="bare",
        ),
        pytest.param(
            "refs/tags/v1.0.0",
            {
                "version": "1.0.0",
                "canonizedVersion": "1.0.0",
                "tag": "v1.0.0",
                "isLatestInChangelog": False,
                "isLatestInSemanticOrder": False,
                "isLatest": False,
                "isPreRelease": False,
                "isPostRelease": False,
                "isUnreleased": False,
                "text": FIND_TEXT,
            },
            id="ref",
        ),
        pytest.param(
            "latest",
            {
                "version": "1.1.0-beta0",
                "canonizedVersion": "1.1.0-beta0",
                "tag": "v1.1.0-beta0",
                "isLatestInChangelog": True,
                "isLatestInSemanticOrder": True,
                "isLatest": True,
                "isPreRelease": True,
                "isPostRelease": False,
                "isUnreleased": False,
                "text": "### Added\n\n- Beta.\n",
            },
            id="latest",
        ),
        pytest.param(
            "unreleased",
            {
                "version": None,
                "canonizedVersion": None,
                "tag": None,
                "isLatestInChangelog": None,
                "isLatestInSemanticOrder": None,
                "isLatest": None,
                "isPreRelease": None,
                "isPostRelease": None,
                "isUnreleased": True,
                "text": "### Added\n\n- Pending.\n",
            },
            id="unreleased",
        ),
    ],
)
def test_find_json(project: Project, query, expected):
    project.write(
        ".cl-keeper.yaml", "add_release_link: false\nversion_format: python-semver\n"
    )
    project.write("CHANGELOG.md", FIND_CHANGELOG)
    project.commit("v1.0.0")
    project.commit("v1.1.0-beta0", date="2025-02-01T12:00:00")
    output = project.root / "out.json"
    # Same flags as in `action.yaml`.
    result = project.run("find", query, "--color=true", "--json", "-o", str(output))
    assert result.returncode == 0, result.stderr
    raw = output.read_text(encoding="utf-8")
    assert "\x1b" not in raw
    assert json.loads(raw) == expected


def test_find_missing_version(project: Project):
    project.write("CHANGELOG.md", SORTED_CHANGELOG)
    result = project.run("find", "9.9.9", "--json")
    assert result.returncode == 1
    assert "Can't find changelog entry" in result.stderr
    assert result.stdout == ""


def test_find_errors(project: Project):
    project.write(
        "CHANGELOG.md",
        """
        # Changelog

        ## 1.0.0 - 2025-01-01

        ### Added

        - Feature.

        ## 1.0.0 - 2025-01-01

        ### Added

        - Feature.
        """,
    )
    assert project.run("find", "1.0.0").returncode == 3
    result = project.run("find", "1.0.0", "--ignore-errors")
    assert result.returncode == 0, result.stderr
    assert "Feature." in result.stdout


def test_find_ignored_release(project: Project):
    project.write(
        ".cl-keeper.yaml",
        "add_release_link: false\nignore_missing_releases_before: 1.0.0\n",
    )
    project.write(
        "CHANGELOG.md",
        "# Changelog\n\n## Unreleased\n\n## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n",
    )
    project.commit("v0.5.0", "v1.0.0")
    result = project.run("find", "v0.5.0", "--json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["version"] == "0.5.0"
    assert data["text"] == ""

    result = project.run("find", "v0.4.0", "--json")
    assert result.returncode == 1


# --- clk check-tag and hooks -------------------------------------------------


@pytest.mark.parametrize(
    ("config", "tag", "expected_code", "message"),
    [
        pytest.param("", "v1.0.0", 0, "", id="valid"),
        pytest.param("", "1.0.0", 1, "should start with", id="no_prefix"),
        pytest.param(
            "version_format: python-strict\n",
            "v1.0.0-b1",
            1,
            "v1.0.0b1",
            id="non_canonical",
        ),
        pytest.param("version_format: none\n", "vwhatever", 0, "", id="none"),
    ],
)
def test_check_tag(project: Project, config, tag, expected_code, message):
    project.write(".cl-keeper.yaml", NO_REPO_CONFIG + config)
    project.write("CHANGELOG.md", SORTED_CHANGELOG)
    result = project.run("check-tag", tag)
    assert result.returncode == expected_code, result.stderr
    assert message in result.stderr


@pytest.mark.parametrize(
    ("ref", "expected_code"),
    [
        pytest.param(None, 0, id="unset"),
        pytest.param("refs/heads/main", 0, id="branch"),
        pytest.param("refs/tags/v1.0.0", 0, id="good_tag"),
        pytest.param("refs/tags/v1.0", 1, id="bad_tag"),
    ],
)
def test_pre_commit_check_tag(project: Project, ref, expected_code):
    project.write("CHANGELOG.md", SORTED_CHANGELOG)
    if ref is not None:
        project.env["PRE_COMMIT_REMOTE_BRANCH"] = ref
    result = project.run("pre-commit-check-tag")
    assert result.returncode == expected_code, result.stderr


@pytest.mark.parametrize(
    ("changed", "ci", "fixed"),
    [
        pytest.param(["other.txt"], False, False, id="unrelated"),
        pytest.param(["CHANGELOG.md"], False, True, id="changelog"),
        pytest.param([".cl-keeper.yaml"], False, True, id="config"),
        pytest.param(["CHANGELOG.md"], True, False, id="ci"),
    ],
)
def test_pre_commit_check(project: Project, changed, ci, fixed):
    project.write("CHANGELOG.md", UNSORTED_CHANGELOG)
    if ci:
        project.env["CI"] = "true"
    result = project.run("pre-commit-check", *changed)
    assert "Traceback" not in result.stderr, result.stderr
    if fixed:
        assert project.read() == _dedent(SORTED_CHANGELOG)
    else:
        assert project.read() == _dedent(UNSORTED_CHANGELOG)
    if ci:
        # In CI the hook only checks, and the unsorted changelog has errors.
        assert result.returncode == 3


# --- release links from git remote -------------------------------------------


def test_links_from_origin(project: Project):
    project.write(".cl-keeper.yaml", "check_repo_tags: false\n")
    project.git("remote", "add", "origin", "https://github.com/example/test.git")
    project.write(
        "CHANGELOG.md",
        "# Changelog\n\n## Unreleased\n\n## 1.0.0 - 2025-01-01\n\n### Added\n\n- x\n",
    )
    result = project.run("fix")
    assert result.returncode == 0, result.stderr
    text = project.read()
    assert "[1.0.0]: https://github.com/example/test/releases/tag/v1.0.0" in text
    assert "[unreleased]: https://github.com/example/test/compare/v1.0.0...HEAD" in text


def test_links_without_origin(project: Project):
    project.write(".cl-keeper.yaml", "check_repo_tags: false\n")
    project.write("CHANGELOG.md", SORTED_CHANGELOG)
    result = project.run("fix")
    assert result.returncode == 1
    assert "Can't detect url" in result.stderr


def test_links_bad_template(project: Project):
    project.write(
        ".cl-keeper.yaml",
        "check_repo_tags: false\nrelease_link_template: 'https://e/{foo}'\n",
    )
    project.write("CHANGELOG.md", SORTED_CHANGELOG)
    result = project.run("fix")
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
