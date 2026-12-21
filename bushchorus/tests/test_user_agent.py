"""Tests for the User-Agent the fetch scripts send and its BUSHCHORUS_CONTACT override."""
from __future__ import annotations

import importlib.util

import pytest

import user_agent


def _load():
    """A separate copy of user_agent, executed under the current BUSHCHORUS_CONTACT.
    The user_agent module the rest of the suite imported keeps its import-time values."""
    spec = importlib.util.spec_from_file_location("user_agent_copy", user_agent.__file__)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def default_ua(monkeypatch):
    """The user_agent copy loaded with BUSHCHORUS_CONTACT unset."""
    monkeypatch.delenv("BUSHCHORUS_CONTACT", raising=False)
    return _load()


def test_default_user_agent_carries_no_email(default_ua):
    assert "@" not in default_ua.USER_AGENT, default_ua.USER_AGENT


def test_default_user_agent_names_the_project(default_ua):
    assert default_ua.USER_AGENT == ("bushchorus/1.0 (+https://bushchorus.au; "
                                     "contact via the bushchorus repository)")


def test_default_contact_points_at_the_repository(default_ua):
    assert default_ua.DEFAULT_CONTACT in default_ua.USER_AGENT


def test_env_var_overrides_the_contact(monkeypatch):
    monkeypatch.setenv("BUSHCHORUS_CONTACT", "someone@example.org")
    mod = _load()
    assert mod.USER_AGENT == ("bushchorus/1.0 (+https://bushchorus.au; "
                              "someone@example.org)")


def test_blank_env_var_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("BUSHCHORUS_CONTACT", "")
    mod = _load()
    assert mod.DEFAULT_CONTACT in mod.USER_AGENT
    assert "@" not in mod.USER_AGENT


def test_header_dict_matches_the_string(default_ua):
    assert default_ua.UA == {"User-Agent": default_ua.USER_AGENT}


def test_the_fetch_scripts_all_share_this_ua(default_ua):
    """The UA that xc_api and species_list_sources send names bushchorus and has no email."""
    for name in ("xc_api", "species_list_sources"):
        script = importlib.import_module(name)
        assert "@" not in script.UA["User-Agent"], name
        assert "bushchorus" in script.UA["User-Agent"], name
