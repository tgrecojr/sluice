"""Tests for the settings: the three lake roots, defaults, and a loud failure on a gap."""

import pytest

from sluice.config import Settings, init_settings

pytestmark = pytest.mark.unit

ROOTS = {"BRONZE_ROOT": "/data/bronze", "SILVER_ROOT": "/data/silver", "GOLD_ROOT": "/data/gold"}


@pytest.fixture
def roots(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env above a fresh temp dir
    for name, value in ROOTS.items():
        monkeypatch.setenv(name, value)


# @spec CORE-RUNTIME-CONFIG-001
def test_reads_the_three_roots_and_defaults(roots, monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("SOMETHING_ELSE", "ignored")
    s = Settings()
    assert (s.bronze_root, s.silver_root, s.gold_root) == tuple(ROOTS.values())
    assert s.log_level == "INFO" and s.environment == "development"


# @spec CORE-RUNTIME-CONFIG-001
def test_names_match_without_regard_to_case(roots, monkeypatch):
    monkeypatch.delenv("GOLD_ROOT")
    monkeypatch.setenv("gold_root", "/lower/gold")
    assert Settings().gold_root == "/lower/gold"


# @spec CORE-RUNTIME-CONFIG-002
@pytest.mark.parametrize("missing", sorted(ROOTS))
def test_a_missing_root_exits_1_and_is_named(roots, monkeypatch, capsys, missing):
    monkeypatch.delenv(missing)
    with pytest.raises(SystemExit) as exc:
        init_settings(Settings)
    assert exc.value.code == 1
    assert missing in capsys.readouterr().err


# @spec CORE-RUNTIME-CONFIG-002
def test_init_settings_returns_settings_when_valid(roots):
    assert isinstance(init_settings(Settings), Settings)


# @spec CORE-RUNTIME-CONFIG-003
def test_dotenv_fills_gaps_but_never_overrides(monkeypatch, tmp_path):
    import importlib

    import sluice.config as config

    (tmp_path / ".env").write_text("GOLD_ROOT=/from/dotenv\nSILVER_ROOT=/from/dotenv\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BRONZE_ROOT", "/data/bronze")
    monkeypatch.setenv("SILVER_ROOT", "/already/set")
    monkeypatch.delenv("GOLD_ROOT", raising=False)
    try:
        reloaded = importlib.reload(config)
        assert reloaded.settings.gold_root == "/from/dotenv"
        assert reloaded.settings.silver_root == "/already/set"
    finally:
        monkeypatch.undo()
        importlib.reload(config)
