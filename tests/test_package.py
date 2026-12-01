"""The package installs and reports the version declared in pyproject.toml."""

import tomllib
from pathlib import Path

import sluice


def test_version_matches_pyproject():
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    declared = tomllib.loads(pyproject.read_text())["project"]["version"]
    assert sluice.__version__ == declared
