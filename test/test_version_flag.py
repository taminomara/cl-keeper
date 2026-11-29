"""`--version` reports the installed distribution's version."""

from __future__ import annotations

import subprocess
import sys

from cl_keeper import __version__


def test_version_flag_prints_the_distribution_version():
    result = subprocess.run(
        [sys.executable, "-m", "cl_keeper", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert __version__ in result.stdout + result.stderr
