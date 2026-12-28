"""The ``babel-refresh-biolink-model`` command line, with its download and config edit stubbed.

The download itself is checked against GitHub by tests/test_biolink_model_vendoring.py's network tests.
"""

import pytest

from src.tools.biolink_model import cli


@pytest.fixture
def calls(monkeypatch):
    calls = []
    manifest = {"biolink_version": "v4.4.6", "commit": "0" * 40}
    monkeypatch.setattr(cli, "fetch_biolink_model_files", lambda version: calls.append(("fetch", version)) or manifest)
    monkeypatch.setattr(cli, "set_config_biolink_version", lambda path, version: calls.append(("config", version)))
    return calls


@pytest.mark.unit
def test_refresh_vendors_and_sets_config(calls):
    assert cli.main(["v4.4.6"]) == 0
    assert calls == [("fetch", "v4.4.6"), ("config", "v4.4.6")]


@pytest.mark.unit
def test_refresh_no_config_leaves_config_alone(calls):
    assert cli.main(["v4.4.6", "--no-config"]) == 0
    assert calls == [("fetch", "v4.4.6")]
