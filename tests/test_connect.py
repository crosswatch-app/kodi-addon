from __future__ import annotations

from pathlib import Path

import pytest

from resources.lib import connect
from resources.lib.config import KEY_STATUS
from resources.lib.connection import Connection, read_connection, write_connection
from resources.lib.constants import (
    CONNECTION_NOT_SAVED,
    LINK_AUTOCLOSE_SECONDS,
    MANUAL_TOKEN,
    MANUAL_URL,
    PAIR_BAD_ADDRESS,
    PAIR_CERTIFICATE,
    PAIR_CODE,
    PAIR_DONE,
    PAIR_FAILED,
    PAIR_INVALID_CODE,
    PAIR_RATE_LIMITED,
    PAIR_UNREACHABLE,
    STATUS_NOT_PAIRED,
    STATUS_PAIRED,
)
from resources.lib.pairing import PairResult
from tests.fakes import FakeKodi

OLD = Connection(url="http://old:8787/webhook/kodiwatcher", token="old-token")
NEW = Connection(url="http://nas:8787/webhook/kodiwatcher", token="tok")


def _path(tmp_path) -> str:
    return str(tmp_path / "profile/addon_data/service.crosswatch/connection.json")


def _kodi(tmp_path, **kwargs) -> FakeKodi:
    return FakeKodi(root=str(tmp_path), **kwargs)


def _paired(tmp_path, **kwargs) -> FakeKodi:
    """Paired before: the connection in its file, the status line in the settings."""
    write_connection(_path(tmp_path), OLD)
    return _kodi(tmp_path, settings={KEY_STATUS: "Paired with Old"}, **kwargs)


def _unchanged(kodi: FakeKodi, tmp_path) -> None:
    assert kodi.writes == []
    assert read_connection(_path(tmp_path)) == OLD


class Exchange:
    def __init__(self, result: PairResult) -> None:
        self.result = result
        self.calls: list[tuple[str, str]] = []

    def __call__(self, address: str, code: str) -> PairResult:
        self.calls.append((address, code))
        return self.result


def test_pairing_stores_the_typed_address_the_token_and_the_status(tmp_path):
    kodi = _kodi(tmp_path, input_answers=["nas:8787", "abc 234"])
    exchange = Exchange(PairResult("paired", token="tok", instance="Living room", status=200))
    assert connect.pair(kodi, exchange) is True
    assert exchange.calls == [("http://nas:8787", "ABC234")]
    assert read_connection(_path(tmp_path)) == NEW
    assert kodi.writes == [(KEY_STATUS, f"#{STATUS_PAIRED}")]
    assert kodi.notifications[-1][1] == f"#{PAIR_DONE}"


def test_the_address_is_prefilled_with_the_last_one_used(tmp_path):
    kodi = _paired(tmp_path, input_answers=["", ""])
    connect.pair(kodi, Exchange(PairResult("failed")))
    assert kodi.input_calls[0][1] == "http://old:8787"


@pytest.mark.parametrize(
    ("result", "message"),
    [
        (PairResult("invalid_code", status=401), f"#{PAIR_INVALID_CODE}"),
        (PairResult("rate_limited", status=429), f"#{PAIR_RATE_LIMITED}"),
        (PairResult("unreachable"), f"#{PAIR_UNREACHABLE}"),
        (PairResult("failed", status=404), f"#{PAIR_FAILED}"),
        (PairResult("certificate"), f"#{PAIR_CERTIFICATE}"),
    ],
)
def test_a_failure_says_why_and_changes_no_setting(result, message, tmp_path):
    kodi = _paired(tmp_path, input_answers=["nas:8787", "ABC234"])
    assert connect.pair(kodi, Exchange(result)) is False
    _unchanged(kodi, tmp_path)
    # A dialog, not a toast: Kodi's toast cuts these messages off.
    assert kodi.ok_calls[-1][1] == message
    assert kodi.notifications == []


def test_cancelling_the_address_asks_nothing_more(tmp_path):
    kodi = _kodi(tmp_path, input_answers=[""])
    exchange = Exchange(PairResult("paired", token="t"))
    assert connect.pair(kodi, exchange) is False
    assert len(kodi.input_calls) == 1
    assert exchange.calls == []


def test_an_impossible_address_is_refused_before_the_code_is_asked(tmp_path):
    kodi = _kodi(tmp_path, input_answers=["ftp://nas"])
    assert connect.pair(kodi, Exchange(PairResult("paired", token="t"))) is False
    assert kodi.ok_calls[-1][1] == f"#{PAIR_BAD_ADDRESS}"
    assert [heading for heading, _ in kodi.input_calls] == [kodi.input_calls[0][0]]


def test_an_address_with_a_bad_port_is_refused_with_the_same_message(tmp_path):
    kodi = _kodi(tmp_path, input_answers=["nas:99999"])
    assert connect.pair(kodi, Exchange(PairResult("paired", token="t"))) is False
    assert kodi.ok_calls[-1][1] == f"#{PAIR_BAD_ADDRESS}"


def test_cancelling_the_code_sends_nothing(tmp_path):
    kodi = _kodi(tmp_path, input_answers=["nas:8787", "  "])
    exchange = Exchange(PairResult("paired", token="t"))
    assert connect.pair(kodi, exchange) is False
    assert kodi.input_calls[1][0] == f"#{PAIR_CODE}"
    assert exchange.calls == []


LINK = {"action": "link", "url": "http://nas:8787/webhook/kodiwatcher", "code": "abc 234"}
PAIRED = PairResult("paired", token="tok", instance="Living room", status=200)


def test_link_asks_with_a_timeout_then_redeems_the_code_like_a_typed_one(tmp_path):
    kodi = _kodi(tmp_path, confirm_answer=True)
    exchange = Exchange(PAIRED)
    assert connect.link(kodi, LINK, exchange) is True
    assert kodi.confirm_calls[0][2] == LINK_AUTOCLOSE_SECONDS
    assert exchange.calls == [("http://nas:8787", "ABC234")]
    assert read_connection(_path(tmp_path)) == NEW
    assert kodi.writes == [(KEY_STATUS, f"#{STATUS_PAIRED}")]
    assert kodi.notifications[-1][1] == f"#{PAIR_DONE}"


def test_link_answered_no_or_timed_out_never_spends_the_code(tmp_path):
    kodi = _paired(tmp_path, confirm_answer=False)
    exchange = Exchange(PAIRED)
    assert connect.link(kodi, LINK, exchange) is False
    assert exchange.calls == []
    _unchanged(kodi, tmp_path)


def test_a_link_with_a_bad_port_is_dropped_without_asking(tmp_path):
    kodi = _paired(tmp_path, confirm_answer=True)
    exchange = Exchange(PAIRED)
    assert connect.link(kodi, {**LINK, "url": "http://nas:99999/webhook/kodiwatcher"}, exchange) is False
    assert kodi.confirm_calls == []
    assert exchange.calls == []
    _unchanged(kodi, tmp_path)


def test_a_link_code_that_fails_says_why_and_changes_nothing(tmp_path):
    kodi = _paired(tmp_path, confirm_answer=True)
    assert connect.link(kodi, LINK, Exchange(PairResult("invalid_code", status=401))) is False
    assert kodi.ok_calls[-1][1] == f"#{PAIR_INVALID_CODE}"
    _unchanged(kodi, tmp_path)


@pytest.mark.parametrize(
    "arguments",
    [
        {"action": "link"},
        {"action": "link", "url": "http://nas/webhook/kodiwatcher"},
        {"action": "link", "code": "ABC234"},
        {"action": "link", "url": "file:///etc/passwd", "code": "ABC234"},
        {"action": "link", "url": "http://nas/webhook/kodiwatcher?token=tok", "code": "ABC234"},
        # The token form CrossWatch sent before contract 1.4: never accepted as a credential.
        {"action": "link", "url": "http://nas/webhook/kodiwatcher", "token": "tok"},
    ],
)
def test_malformed_link_arguments_never_reach_a_dialog(arguments, tmp_path):
    kodi = _kodi(tmp_path, confirm_answer=True)
    exchange = Exchange(PAIRED)
    assert connect.link(kodi, arguments, exchange) is False
    assert kodi.confirm_calls == []
    assert exchange.calls == []
    assert kodi.writes == []


def test_unpair_clears_url_token_and_status_after_a_yes(tmp_path):
    kodi = _paired(tmp_path, confirm_answer=True)
    assert connect.unpair(kodi) is True
    assert read_connection(_path(tmp_path)) == Connection()
    assert kodi.writes == [(KEY_STATUS, f"#{STATUS_NOT_PAIRED}")]


def test_unpair_answered_no_changes_nothing(tmp_path):
    kodi = _paired(tmp_path, confirm_answer=False)
    assert connect.unpair(kodi) is False
    _unchanged(kodi, tmp_path)


def test_arguments_are_split_on_the_first_equals_sign(tmp_path):
    assert connect.parse_arguments(["action=link", "url=http://h/?a=b", "stray"]) == {
        "action": "link",
        "url": "http://h/?a=b",
    }


def test_the_rate_limit_message_does_not_promise_a_minute(tmp_path):
    """CrossWatch allows 10 wrong codes in 10 minutes and forgets each as it expires."""
    po = Path(__file__).resolve().parents[1] / "resources" / "language" / "resource.language.en_gb" / "strings.po"
    text = po.read_text(encoding="utf-8")
    assert 'msgctxt "#30067"\nmsgid "Too many tries. Wait a few minutes and try again."' in text


def test_manual_setup_stores_a_pasted_url_with_its_token(tmp_path):
    kodi = _kodi(tmp_path, input_answers=["http://nas:8787/webhook/kodiwatcher?token=tok"])
    assert connect.manual(kodi) is True
    assert read_connection(_path(tmp_path)) == NEW
    # One question: the token came with the URL. The status waits for the ping reply.
    assert len(kodi.input_calls) == 1
    assert kodi.writes == []


def test_manual_setup_asks_for_the_token_when_the_url_has_none(tmp_path):
    kodi = _paired(tmp_path, input_answers=["http://nas:8787/webhook/kodiwatcher", " tok "])
    assert connect.manual(kodi) is True
    assert kodi.input_calls[0] == (f"#{MANUAL_URL}", OLD.url)
    assert kodi.input_calls[1][0] == f"#{MANUAL_TOKEN}"
    assert read_connection(_path(tmp_path)) == NEW


@pytest.mark.parametrize("answers", [[""], ["http://nas:8787/webhook/kodiwatcher", ""]])
def test_a_cancelled_manual_setup_changes_nothing(answers, tmp_path):
    kodi = _paired(tmp_path, input_answers=answers)
    assert connect.manual(kodi) is False
    _unchanged(kodi, tmp_path)


@pytest.mark.parametrize(
    "typed",
    [
        "nas:8787/webhook/kodiwatcher",
        "file:///etc/passwd?token=t",
        "http://?token=t",
        "http://[::1:8787/webhook/kodiwatcher",
        "http://nas:notaport/webhook/kodiwatcher",
        "http://user:pa\uff1fss@nas:8787/webhook/kodiwatcher",
        "http://nas:8787/webhook/kodiwatcher#settings",
    ],
)
def test_a_manual_url_that_is_not_http_is_refused(typed, tmp_path):
    kodi = _paired(tmp_path, input_answers=[typed, "tok"])
    assert connect.manual(kodi) is False
    assert kodi.ok_calls[-1][1] == f"#{PAIR_BAD_ADDRESS}"
    _unchanged(kodi, tmp_path)


def test_a_connection_that_cannot_be_saved_says_so_and_writes_no_status(tmp_path):
    (tmp_path / "profile").write_text("a file where the folder should be")
    kodi = _kodi(tmp_path, input_answers=["nas:8787", "ABC234"])
    assert connect.pair(kodi, Exchange(PAIRED)) is False
    assert kodi.ok_calls[-1][1] == f"#{CONNECTION_NOT_SAVED}"
    assert kodi.writes == []
    assert kodi.notifications == []
