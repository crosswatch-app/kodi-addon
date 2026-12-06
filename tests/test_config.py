from __future__ import annotations

import pytest

from resources.lib.config import (
    KEY_SYNC_ENABLED,
    KEY_SYNC_SEND_REMOVALS,
    KEY_SYNC_SHARED_RULE,
    Settings,
    read_settings,
)
from resources.lib.connection import Connection, write_connection
from resources.lib.sync.settings import SyncSettings
from tests.fakes import FakeKodi


def test_defaults_when_nothing_is_configured():
    got: Settings = read_settings(FakeKodi())
    assert got.progress_interval_seconds == 60
    assert got.index_ttl_seconds == 3600
    assert got.movie_prompts is True
    assert got.skip_pkc is True
    assert got.debug_logging is False
    assert got.webhook_url() is None


def test_before_connection_json_the_old_settings_count():
    kodi = FakeKodi(settings={"webhook_base_url": "http://host:8787/webhook/kodiwatcher", "webhook_token": "tok"})
    assert read_settings(kodi).webhook_url() == "http://host:8787/webhook/kodiwatcher"


def test_webhook_url_is_none_without_a_base():
    assert read_settings(FakeKodi(settings={"webhook_token": "tok"})).webhook_url() is None


def test_webhook_url_is_none_without_a_token():
    kodi = FakeKodi(settings={"webhook_base_url": "http://host/webhook/kodiwatcher"})
    assert read_settings(kodi).webhook_url() is None


def test_a_base_url_with_a_trailing_slash_loses_it():
    kodi = FakeKodi(settings={"webhook_base_url": "http://host/webhook/kodiwatcher/", "webhook_token": "tok"})
    assert read_settings(kodi).webhook_url() == "http://host/webhook/kodiwatcher"


def test_a_pasted_url_is_split_into_endpoint_and_token():
    kodi = FakeKodi(settings={"webhook_base_url": "http://host:8787/webhook/kodiwatcher?token=a%26b"})
    got = read_settings(kodi)
    assert got.webhook_base_url == "http://host:8787/webhook/kodiwatcher"
    assert got.webhook_token == "a&b"


def test_a_pasted_token_wins_over_the_stored_one():
    kodi = FakeKodi(settings={"webhook_base_url": "http://host/webhook/kodiwatcher?token=new", "webhook_token": "old"})
    assert read_settings(kodi).webhook_token == "new"


def test_connection_json_wins_over_the_old_settings(tmp_path):
    kodi = FakeKodi(
        settings={"webhook_base_url": "http://old/webhook/kodiwatcher", "webhook_token": "old"}, root=str(tmp_path)
    )
    path = tmp_path / "profile/addon_data/service.crosswatch/connection.json"
    assert write_connection(str(path), Connection(url="http://new/webhook/kodiwatcher", token="new"))
    got = read_settings(kodi)
    assert (got.webhook_base_url, got.webhook_token) == ("http://new/webhook/kodiwatcher", "new")


def test_an_unpaired_connection_json_still_wins(tmp_path):
    # After Unpair, an old copy of the settings saved over them must not pair again.
    kodi = FakeKodi(
        settings={"webhook_base_url": "http://old/webhook/kodiwatcher", "webhook_token": "old"}, root=str(tmp_path)
    )
    assert write_connection(str(tmp_path / "profile/addon_data/service.crosswatch/connection.json"), Connection())
    assert read_settings(kodi).webhook_url() is None


def test_movie_prompts_can_be_switched_off():
    kodi = FakeKodi(settings={"movie_prompts": "false"})
    assert read_settings(kodi).movie_prompts is False


def test_progress_interval_falls_back_when_unset_or_zero():
    assert read_settings(FakeKodi(settings={"progress_interval_seconds": "0"})).progress_interval_seconds == 60


def test_progress_interval_is_read_from_settings():
    kodi = FakeKodi(settings={"progress_interval_seconds": "30"})
    assert read_settings(kodi).progress_interval_seconds == 30


def test_pkc_playback_is_skipped_by_default():
    assert read_settings(FakeKodi()).skip_pkc is True


def test_pkc_skipping_can_be_switched_off():
    assert read_settings(FakeKodi(settings={"skip_pkc": "false"})).skip_pkc is False


def test_device_name_falls_back_to_the_friendly_name():
    kodi = FakeKodi(info_labels={"System.FriendlyName": "Living room"})
    assert read_settings(kodi).device_name == "Living room"


def test_settings_is_frozen():
    got = read_settings(FakeKodi())
    try:
        got.progress_interval_seconds = 5  # type: ignore[misc]
    except Exception:
        return
    raise AssertionError("Settings must be immutable")


def test_rating_is_off_by_default():
    settings = read_settings(FakeKodi())
    assert settings.rating_kinds == frozenset()
    assert settings.rating_at_end is False
    assert settings.rating_shared is False
    assert settings.rating_write_library is False


@pytest.mark.parametrize(
    ("value", "kinds"),
    [("0", set()), ("1", {"movie"}), ("2", {"episode"}), ("3", {"movie", "episode"}), ("9", set())],
)
def test_ask_for_a_rating_maps_to_kinds(value, kinds):
    kodi = FakeKodi(settings={"rating_ask": value})
    assert read_settings(kodi).rating_kinds == frozenset(kinds)


def test_when_to_ask_and_the_rating_toggles_are_read():
    kodi = FakeKodi(settings={"rating_when": "1", "rating_shared": "true", "rating_write_library": "true"})
    settings = read_settings(kodi)
    assert settings.rating_at_end and settings.rating_shared and settings.rating_write_library


def test_the_library_sync_switch_is_on_by_default():
    # It counts only once Start has run, and no script writes it, so on is the safe default.
    got = read_settings(FakeKodi())
    assert got.sync_enabled is True
    assert got.sync_settings == SyncSettings(send_removals=False, shared_rule="everyone")


def test_the_library_sync_switch_can_be_turned_off():
    assert read_settings(FakeKodi(settings={KEY_SYNC_ENABLED: "false"})).sync_enabled is False


def test_library_sync_settings_are_read():
    got = read_settings(
        FakeKodi(
            settings={
                KEY_SYNC_ENABLED: "true",
                KEY_SYNC_SEND_REMOVALS: "true",
                KEY_SYNC_SHARED_RULE: "1",
            }
        )
    )
    assert got.sync_enabled is True
    assert got.sync_settings == SyncSettings(send_removals=True, shared_rule="anyone")


def test_an_unknown_shared_rule_reads_as_everyone():
    assert read_settings(FakeKodi(settings={KEY_SYNC_SHARED_RULE: "7"})).sync_settings.shared_rule == "everyone"
