"""The options of the Home Assistant app become the settings of Fuffies."""

import importlib.util
import json
import stat
import tomllib
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "entrypoint", Path(__file__).parent.parent / "home-assistant" / "entrypoint.py")
entrypoint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(entrypoint)


@pytest.fixture
def start(tmp_path, monkeypatch):
    monkeypatch.setattr(entrypoint, "OPTIONS", tmp_path / "options.json")
    monkeypatch.setattr(entrypoint, "RUN", tmp_path / "run")
    monkeypatch.setattr(entrypoint.os, "getuid", lambda: 1000)

    def run(options, **env):
        entrypoint.OPTIONS.write_text(json.dumps(options), encoding="utf-8")
        entrypoint.home_assistant(env)
        return env
    return run


def test_sensors_are_read_through_the_supervisor(start):
    env = start({"sensors": ["sensor.checking", 'sensor.ü = Assets:"Bank"'], "folders": ["/media/statements"]},
                SUPERVISOR_TOKEN="made-up")
    sources = tomllib.loads(Path(env["FUFFIES_SOURCES"]).read_text(encoding="utf-8"))["source"]
    assert [s["kind"] for s in sources] == ["homeassistant", "folder"]
    assert sources[0]["entities"] == ["sensor.checking", 'sensor.ü = Assets:"Bank"']
    token = Path(sources[0]["token"]["file"])
    assert token.read_text(encoding="utf-8") == "made-up"
    assert stat.S_IMODE(token.stat().st_mode) == 0o400
    assert "made-up" not in str(env)
    assert env["FUFFIES_FOLDERS"] == "/media/statements"


def test_nothing_set_adds_nothing(start):
    env = start({"sensors": [], "folders": [], "logos": {"logo_dev_key": ""}}, SUPERVISOR_TOKEN="made-up")
    assert "FUFFIES_SOURCES" not in env
    assert "FUFFIES_LOGO_DEV_KEY_FILE" not in env


def test_logo_keys_become_files(start):
    env = start({"logos": {"logo_dev_key": "pk_example"}})
    assert Path(env["FUFFIES_LOGO_DEV_KEY_FILE"]).read_text(encoding="utf-8") == "pk_example"


def test_ai_for_statements(start):
    env = start({"ai": {"url": "http://ai.example/v1", "model": "small", "key": "made-up"}})
    settings = tomllib.loads(Path(env["FUFFIES_SOURCES"]).read_text(encoding="utf-8"))
    assert settings["ai"]["url"] == "http://ai.example/v1" and settings["ai"]["model"] == "small"
    assert Path(settings["ai"]["key"]["file"]).read_text(encoding="utf-8") == "made-up"
    assert "FUFFIES_SOURCES" not in start({"ai": {"url": "", "model": "small"}})


@pytest.mark.parametrize("options", [{"folders": ["/etc"]}, {"folders": ["/share/../etc"]}, {"inbox": "/media/in"}])
def test_other_folders_are_refused(start, options):
    with pytest.raises(SystemExit):
        start(options)


def test_the_starter_ledger_is_valid_and_never_replaces_one(tmp_path):
    from fuffies.ledger import Ledger
    path = tmp_path / "main.beancount"
    entrypoint.starter(path)
    ledger = Ledger(path)
    assert not ledger.errors
    path.write_text("; mine", encoding="utf-8")
    entrypoint.starter(path)
    assert path.read_text(encoding="utf-8") == "; mine"


def test_the_declared_sources_are_valid(start):
    """What the app writes must fit the fields of the sources."""
    from fuffies.sources.folder import Folder
    from fuffies.sources.homeassistant import HomeAssistant
    env = start({"sensors": ["sensor.checking"], "folders": ["/share/in"]}, SUPERVISOR_TOKEN="made-up")
    given = tomllib.loads(Path(env["FUFFIES_SOURCES"]).read_text(encoding="utf-8"))["source"]
    for source, kind in zip(given, (HomeAssistant, Folder), strict=True):
        assert source.keys() - {"kind", "name"} == {f.name for f in kind.fields if f.needed}
