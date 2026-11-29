import datetime
import logging
import os
import subprocess

import pytest
import yuio.app
import yuio.exec

from cl_keeper.config import Config, IssueCode, LinkTemplates, ReleaseLinkPreset
from cl_keeper.context import Context
from cl_keeper.vcs import detect_origin, get_repo_versions


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        (None, None),
        ("https://example.com/", None),
        (
            "git+https://github.com/example/test.git",
            ReleaseLinkPreset.GITHUB.get_links().update_vars(
                dict(host="github.com", repo="example/test"), override=True
            ),
        ),
        (
            "git+https://gist.github.com/example/test.git",
            ReleaseLinkPreset.GITHUB.get_links().update_vars(
                dict(host="gist.github.com", repo="example/test"), override=True
            ),
        ),
        (
            "git+https://gitlab.com/example/test.git",
            ReleaseLinkPreset.GITLAB.get_links().update_vars(
                dict(host="gitlab.com", repo="example/test"), override=True
            ),
        ),
        pytest.param(
            "git+https://bitbucket.org/example/test.git",
            None,
        ),
        ("git+https://friendco.de/owner@user/repo.git", None),
    ],
)
def test_detect_origin(origin, expected, tmp_path):
    dir = tmp_path / "repo"
    dir.mkdir()
    yuio.exec.exec("git", "init", str(dir), cwd=dir)
    if origin:
        yuio.exec.exec(
            "git", "remote", "add", "remote", origin, level=logging.INFO, cwd=dir
        )
    result = detect_origin(dir)
    assert result == expected


def test_get_repo_versions(tmp_path):
    dir = tmp_path / "repo"
    dir.mkdir()
    gitconfig = tmp_path / "gitconfig"
    gitconfig.touch()
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(gitconfig),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }

    def git(*args, **extra_env):
        subprocess.run(
            ["git", *args],
            cwd=dir,
            env={**env, **extra_env},
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    for i, tags in enumerate([["v1.0.0", "foo"], ["v1.1.0-beta1", "v1.x", "1.2.0"]]):
        git(
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            f"commit {i}",
            GIT_AUTHOR_DATE=f"2025-01-0{i + 1}T12:00:00",
            GIT_COMMITTER_DATE=f"2025-02-0{i + 1}T12:00:00",
        )
        for tag in tags:
            git("tag", tag)

    ctx = Context(
        dir,
        dir,
        "",
        Config().process_config(),
        False,
        LinkTemplates("", "", "", {}),
        False,
    )
    versions = get_repo_versions(dir, ctx)

    assert {
        key: (v.version, v.author_date, v.committer_date) for key, v in versions.items()
    } == {
        "1.0.0": ("1.0.0", datetime.date(2025, 1, 1), datetime.date(2025, 2, 1)),
        "1.1.0-beta1": (
            "1.1.0-beta1",
            datetime.date(2025, 1, 2),
            datetime.date(2025, 2, 2),
        ),
        "1.x": ("1.x", datetime.date(2025, 1, 2), datetime.date(2025, 2, 2)),
    }
    assert versions["1.x"].parsed_version is None
    assert [code for _, _, _, code, _, _ in ctx._messages] == [IssueCode.INVALID_TAG]  # type: ignore


def test_get_repo_versions_not_a_repo(tmp_path):
    ctx = Context(
        tmp_path,
        tmp_path,
        "",
        Config().process_config(),
        False,
        LinkTemplates("", "", "", {}),
        False,
    )
    with pytest.raises(yuio.app.AppError, match="not a git repository"):
        get_repo_versions(tmp_path, ctx)
