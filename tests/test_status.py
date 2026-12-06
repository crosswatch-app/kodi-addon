from __future__ import annotations

import pytest

from resources.lib import status
from resources.lib.config import KEY_STATUS, KEY_SYNC_STATE
from resources.lib.constants import (
    STATUS_NOT_PAIRED,
    STATUS_PAIRED,
    SYNC_LINE_ID_CHANGED,
    SYNC_LINE_NOT_SET_UP,
    SYNC_LINE_ON,
    SYNC_LINE_OTHER_DEVICE,
    SYNC_LINE_STOPPED,
)
from resources.lib.sync.files import StartedFile
from tests.fakes import FakeKodi


def test_fill_replaces_each_placeholder_in_order():
    assert (
        status.fill("Paired with %s at %s", "Living room", "http://nas:8787")
        == "Paired with Living room at http://nas:8787"
    )


def test_address_of_keeps_scheme_and_host_only():
    assert status.address_of("http://user:pw@nas:8787/webhook/kodiwatcher?x=1") == "http://nas:8787"


def test_address_of_returns_an_unparseable_url_unchanged():
    assert status.address_of("http://[::1/hook") == "http://[::1/hook"


def test_the_lines_use_their_strings():
    kodi = FakeKodi()
    assert status.paired(kodi, "Living room", "http://nas/webhook/kodiwatcher") == f"#{STATUS_PAIRED}"
    assert status.not_paired(kodi) == f"#{STATUS_NOT_PAIRED}"


def test_write_skips_an_unchanged_line():
    kodi = FakeKodi(settings={KEY_STATUS: "Not paired"})
    assert status.write(kodi, "Not paired") is False
    assert status.write(kodi, "Paired") is True
    assert kodi.writes == [(KEY_STATUS, "Paired")]


SYNC_CONNECTION = "c"


@pytest.mark.parametrize(
    ("started", "device", "line"),
    [
        (None, "box", SYNC_LINE_NOT_SET_UP),
        (StartedFile(connection="other", start_id="s"), "box", SYNC_LINE_NOT_SET_UP),
        (StartedFile(connection="c", start_id="s"), "box", SYNC_LINE_ON),
        (StartedFile(connection="c", start_id="s", stopped=True), "box", SYNC_LINE_STOPPED),
        (StartedFile(connection="c", start_id="s", paused=True, paused_reason="turned_off"), "box", SYNC_LINE_STOPPED),
        (StartedFile(connection="c", start_id="s", paused=True, paused_reason="not_sync_device"), "box",
         SYNC_LINE_OTHER_DEVICE),
        (StartedFile(connection="c", start_id="s", bound_device="old"), "box", SYNC_LINE_ID_CHANGED),
    ],
)  # fmt: skip
def test_the_sync_line_says_what_the_started_file_says(started, device, line):
    assert status.sync_line(FakeKodi(), started, SYNC_CONNECTION, device) == f"#{line}"


def test_the_sync_line_is_written_only_when_it_changes():
    kodi = FakeKodi()
    assert status.write_sync(kodi, "On") is True
    assert status.write_sync(kodi, "On") is False
    assert kodi.writes == [(KEY_SYNC_STATE, "On")]
