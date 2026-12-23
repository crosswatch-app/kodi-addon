from __future__ import annotations

import json
import os
import stat

from resources.lib.connection import (
    LEGACY_TOKEN,
    LEGACY_URL,
    Connection,
    current,
    migrate,
    read_connection,
    split_token,
    write_connection,
)
from tests.fakes import FakeKodi

URL = "http://cw:8787/webhook/kodiwatcher"


def _path(tmp_path) -> str:
    return str(tmp_path / "profile/addon_data/service.crosswatch/connection.json")


def test_a_connection_survives_a_round_trip(tmp_path):
    assert write_connection(_path(tmp_path), Connection(url=URL, token="tok"))
    assert read_connection(_path(tmp_path)) == Connection(url=URL, token="tok")


def test_the_file_is_private(tmp_path):
    write_connection(_path(tmp_path), Connection(url=URL, token="tok"))
    assert stat.S_IMODE(os.stat(_path(tmp_path)).st_mode) == 0o600


def test_no_file_reads_as_none(tmp_path):
    assert read_connection(_path(tmp_path)) is None


def test_a_damaged_or_foreign_file_reads_as_none(tmp_path):
    path = _path(tmp_path)
    os.makedirs(os.path.dirname(path))
    for text in ("{not json", json.dumps({"version": 2, "url": URL, "token": "t"}), json.dumps({"version": 1})):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        assert read_connection(path) is None


def test_split_token_keeps_other_query_parameters():
    assert split_token("http://host/hook?a=1&token=t&b=2") == ("http://host/hook?a=1&b=2", "t")


def test_split_token_leaves_a_url_without_a_token_alone():
    assert split_token("http://host/hook?a=1") == ("http://host/hook?a=1", "")


def test_split_token_survives_an_unparseable_url():
    assert split_token("http://[::1/hook?token=t") == ("http://[::1/hook?token=t", "")


def test_migrate_moves_the_old_settings_and_clears_them(tmp_path):
    kodi = FakeKodi(settings={LEGACY_URL: URL, LEGACY_TOKEN: "tok"}, root=str(tmp_path))
    assert migrate(kodi) is True
    assert read_connection(_path(tmp_path)) == Connection(url=URL, token="tok")
    assert kodi.settings[LEGACY_URL] == "" and kodi.settings[LEGACY_TOKEN] == ""
    assert current(kodi) == Connection(url=URL, token="tok")


def test_migrate_splits_a_pasted_url(tmp_path):
    kodi = FakeKodi(settings={LEGACY_URL: f"{URL}?token=pasted", LEGACY_TOKEN: "old"}, root=str(tmp_path))
    migrate(kodi)
    assert read_connection(_path(tmp_path)) == Connection(url=URL, token="pasted")


def test_migrate_runs_once_so_old_settings_saved_back_change_nothing(tmp_path):
    kodi = FakeKodi(settings={LEGACY_URL: URL, LEGACY_TOKEN: "tok"}, root=str(tmp_path))
    migrate(kodi)
    write_connection(_path(tmp_path), Connection())
    # Kodi's add-on info screen saves the settings it loaded before the move.
    kodi.settings.update({LEGACY_URL: URL, LEGACY_TOKEN: "tok"})
    assert migrate(kodi) is False
    assert current(kodi) == Connection()


def test_migrate_without_old_settings_still_marks_the_move(tmp_path):
    kodi = FakeKodi(root=str(tmp_path))
    assert migrate(kodi) is True
    assert kodi.writes == []
    kodi.settings.update({LEGACY_URL: URL, LEGACY_TOKEN: "tok"})
    assert current(kodi) == Connection()


def test_a_failed_move_keeps_the_old_settings(tmp_path):
    blocked = tmp_path / "profile"
    blocked.write_text("a file where the folder should be")
    kodi = FakeKodi(settings={LEGACY_URL: URL, LEGACY_TOKEN: "tok"}, root=str(tmp_path))
    assert migrate(kodi) is False
    assert kodi.writes == []
    assert current(kodi) == Connection(url=URL, token="tok")


def test_a_password_with_a_question_mark_is_not_cut_at_it():
    url = "http://user:12?x&token=y@nas:8787/webhook/kodiwatcher"
    assert split_token(url) == (url, "")
