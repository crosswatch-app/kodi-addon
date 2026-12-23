from __future__ import annotations

import http.client
import itertools
import json
import ssl
import threading
import time
import traceback
from dataclasses import replace
from typing import Any

import pytest

from resources.lib import log as logmod
from resources.lib.constants import (
    HTTP_TIMEOUT_SECONDS,
    RETRY_BUDGET_SECONDS,
    SHUTDOWN_HTTP_TIMEOUT_SECONDS,
)
from resources.lib.models import Device, EventKind, MediaItem, PingEvent, PlaybackEvent
from resources.lib.outbox import Outbox, config_fingerprint
from resources.lib.payload import build_payload
from resources.lib.reporter import (
    Event,
    EventSink,
    HttpReporter,
    InvalidWebhookUrl,
    LogReporter,
    OutboxLane,
    ReporterQueue,
    Verdict,
    error_text,
    event_kind,
    target_of,
    validate_webhook_url,
)
from resources.lib.sync.reply import PingTicket, connection_id

DEVICE = Device(id="htpc-1", name="Living room")

MEDIA = MediaItem(
    media_type="episode",
    library_id=5,
    show_library_id=42,
    title="Example",
    year=2026,
    season=1,
    episode=1,
    episode_title=None,
)


def _event(kind: EventKind = "stop") -> PlaybackEvent:
    return PlaybackEvent(
        kind=kind,
        event_id="e-1",
        session_id="s-1",
        sent_at="2026-09-19T20:00:00Z",
        media=MEDIA,
        viewers=("anna",),
        viewers_source="playlist",
        position_ms=1_000,
        duration_ms=2_000,
        percent=50.0,
    )


@pytest.fixture
def lines():
    logmod.reset()
    captured: list[str] = []
    logmod.configure(log_dir=None, debug=True, sink=lambda msg, level: captured.append(msg))
    yield captured
    logmod.reset()


@pytest.fixture
def debug_log(tmp_path):
    """DEBUG goes only to the addon's own file, never to Kodi's log, so read it from there."""
    logmod.reset()
    logmod.configure(log_dir=str(tmp_path), debug=True, sink=lambda msg, level: None)
    yield lambda: (tmp_path / "crosswatch.log").read_text(encoding="utf-8")
    logmod.reset()


@pytest.fixture
def reporter_factory():
    """Build reporters on a virtual clock that the fake sleeper advances.

    Both halves matter. A real sleeper makes a retrying test block for the whole budget. But
    a no-op sleeper on a REAL clock is worse than it looks: the budget is then consumed only
    by wall time, so a permanently failing peer spins at full speed for two minutes instead
    of failing fast. Sleeping has to move the clock, exactly as it does in production.
    """
    abort = threading.Event()
    now = [0.0]

    def build(url: str, **kwargs) -> HttpReporter:
        def sleeper(seconds: float) -> bool:
            now[0] += seconds
            return False

        kwargs.setdefault("token", "tok")
        kwargs.setdefault("abort", abort)
        kwargs.setdefault("clock", lambda: now[0])
        kwargs.setdefault("sleeper", sleeper)
        return HttpReporter(url, **kwargs)

    return build


CROSSWATCH_401 = b'{"ok": false, "error": "invalid_token", "crosswatch_version": "0.13.6"}'


class FakeResponse:
    def __init__(self, status=200, body=b'{"ok": true}') -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body


class FakeConnection:
    def __init__(self, response: FakeResponse | None = None, raises: Exception | None = None) -> None:
        self.response = response or FakeResponse()
        self.raises = raises
        self.requests: list[tuple[str, str, Any]] = []
        self.closed = False

    def request(self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> None:
        if self.raises:
            raise self.raises
        self.requests.append((method, path, body))

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def test_validate_accepts_http_and_https():
    assert validate_webhook_url("http://host/webhook/kodi?profile=t").startswith("http://")
    assert validate_webhook_url("https://host/webhook/kodi?profile=t").startswith("https://")


def test_validate_rejects_a_file_url():
    with pytest.raises(InvalidWebhookUrl):
        validate_webhook_url("file:///etc/passwd")


def test_validate_rejects_a_scheme_less_url():
    with pytest.raises(InvalidWebhookUrl):
        validate_webhook_url("crosswatch.local/webhook/kodi?profile=t")


@pytest.mark.parametrize("port", ["99999", "abc", "0", "-1"])
def test_validate_rejects_a_port_no_server_listens_on(port):
    with pytest.raises(InvalidWebhookUrl):
        validate_webhook_url(f"http://host:{port}/webhook/kodiwatcher")
    with pytest.raises(InvalidWebhookUrl):
        target_of(f"http://host:{port}/webhook/kodiwatcher")


def test_target_keeps_a_valid_port():
    assert target_of("http://host:65535/webhook/kodiwatcher").port == 65535


def test_validate_error_never_contains_the_token():
    try:
        validate_webhook_url("crosswatch.local/webhook/kodi?profile=secrettoken")
    except InvalidWebhookUrl as exc:
        assert "secrettoken" not in str(exc)
    else:
        raise AssertionError("expected InvalidWebhookUrl")


@pytest.mark.parametrize("password", ["p@ss", "p'ss", 'p"ss', "p ss", "p/ss"])
def test_validate_error_never_contains_a_password(password):
    with pytest.raises(InvalidWebhookUrl) as raised:
        validate_webhook_url(f"ftp://user:{password}@host:8787/webhook/kodiwatcher")
    assert "ss" not in str(raised.value)


@pytest.mark.parametrize("password", ["p@ss", "p'ss", "p ss"])
def test_a_failed_delivery_never_logs_a_password_in_the_address(password, lines, reporter_factory):
    url = f"http://user:{password}@host/webhook/kodiwatcher"
    connection = FakeConnection(raises=OSError(f"connection refused to {url}"))
    reporter = reporter_factory(url, connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event(), DEVICE) is False
    failed = [line for line in lines if "reporter.failed" in line]
    assert failed and not any("ss" in line for line in failed)


def test_a_piece_of_a_password_taken_for_the_host_never_reaches_the_log(lines, reporter_factory):
    """The password "p@s s/x" ends the address at its slash, so "s s" becomes the host, and
    http.client's own error quotes it without an "@"."""
    reporter = reporter_factory("http://user:p@s s/x@host:8787/webhook/kodiwatcher")
    assert reporter.report(_event(), DEVICE) is False
    failed = [line for line in lines if "reporter.failed" in line]
    assert failed and all("error=InvalidURL" in line and "s s" not in line for line in failed)


@pytest.mark.parametrize(
    "url",
    [
        "http://user:pa?ss%40host%3A8787%2Fwebhook%2Fkodiwatcher%3Fx=1",
        "http://user:pass\uff20host:8787/webhook/kodiwatcher",
        "http://user:12/ss\uff20host:8787/webhook/kodiwatcher",
        "http://nas:8787/webhook/kodiwatcher",
    ],
)
@pytest.mark.parametrize("answer", [None, b"{}", b'{"ok": true}', b'{"ok": true, "ignored": true}', b"<html>"])
def test_no_piece_of_the_address_is_ever_logged(url, answer, lines, reporter_factory):
    raises = OSError(f"no route to {url}") if answer is None else None
    connection = FakeConnection(FakeResponse(body=answer or b""), raises)
    try:
        reporter = reporter_factory(url, connection_factory=lambda *a, **k: connection)
        reporter.report(_event(), DEVICE)
    except InvalidWebhookUrl as exc:
        lines.append(str(exc))
    assert lines
    assert not any(piece in line for line in lines for piece in ("user", "pa?", "pass", "ss\uff20", "nas", "8787"))


@pytest.mark.parametrize(
    ("exc", "text"),
    [
        (ConnectionRefusedError(111, "Connection refused"), "ConnectionRefusedError: Connection refused"),
        (TimeoutError("timed out"), "TimeoutError"),
        (http.client.InvalidURL("URL can't contain control characters. 's s'"), "InvalidURL"),
        (UnicodeError("label 'ss' too long"), "UnicodeError"),
    ],
)
def test_a_connection_error_is_logged_as_its_type_and_the_systems_reason(exc, text):
    assert error_text(exc) == text


def test_a_certificate_error_keeps_its_code_but_not_the_host():
    exc = ssl.SSLCertVerificationError(1, "certificate verify failed: Hostname mismatch, not valid for 'ss'")
    exc.reason = "CERTIFICATE_VERIFY_FAILED"
    assert error_text(exc) == "SSLCertVerificationError: CERTIFICATE_VERIFY_FAILED"


def test_a_refused_address_leaves_no_login_in_a_traceback():
    with pytest.raises(InvalidWebhookUrl) as raised:
        validate_webhook_url("http://user:pa\uff1fss@host:8787/webhook/kodiwatcher")
    assert "ss" not in "".join(traceback.format_exception_only(type(raised.value), raised.value))
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_log_reporter_reports_success_and_keeps_names_out_of_info(lines, reporter_factory):
    assert LogReporter().report(_event(), DEVICE) is True
    info = [line for line in lines if "reporter.event" in line]
    assert info and "anna" not in info[0]


def test_http_reporter_posts_the_built_payload(reporter_factory):
    connection = FakeConnection()
    reporter = reporter_factory("http://host/webhook/kodi?profile=tok", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event(), DEVICE) is True
    method, path, body = connection.requests[0]
    assert method == "POST"
    assert path == "/webhook/kodi?profile=tok"
    assert json.loads(body)["event"] == "stop"


def test_each_event_gets_its_own_connection_and_closes_it(reporter_factory):
    """Events are a minute or more apart and CrossWatch closes an idle keep-alive after
    about five seconds, so a reused socket is almost always already dead."""
    made: list[FakeConnection] = []

    def factory(*args, **kwargs):
        made.append(FakeConnection())
        return made[-1]

    reporter = reporter_factory("http://host/webhook/kodi?profile=tok", connection_factory=factory)
    reporter.report(_event(), DEVICE)
    reporter.report(_event(), DEVICE)
    assert len(made) == 2
    assert all(connection.closed for connection in made)


def test_a_failed_attempt_still_closes_its_connection(reporter_factory):
    made: list[FakeConnection] = []

    def factory(*args, **kwargs):
        made.append(FakeConnection(FakeResponse(401, b"{}")))
        return made[-1]

    reporter = reporter_factory("http://host/hook", connection_factory=factory)
    reporter.report(_event(), DEVICE)
    assert made and all(connection.closed for connection in made)


def test_an_ignored_response_is_not_delivery(lines, reporter_factory):
    connection = FakeConnection(FakeResponse(200, b'{"ok": true, "ignored": true, "error": "invalid_profile"}'))
    reporter = reporter_factory("http://host/webhook/kodi?profile=tok", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event(), DEVICE) is False
    assert any("reporter.rejected" in line and "invalid_profile" in line for line in lines)


def test_rated_routes_are_logged_and_count_as_delivered(lines, reporter_factory):
    body = b'{"ok": true, "ignored": false, "rated": [{"id": "R1", "sink": "trakt", "ok": true}, {"id": "R2", "sink": "plex", "ok": false}]}'
    connection = FakeConnection(FakeResponse(200, body))
    reporter = reporter_factory("http://host/webhook/kodi", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event("rate"), DEVICE) is True
    assert len(connection.requests) == 1
    assert any("reporter.rated" in line and "routes=2" in line and "failed=1" in line for line in lines)


@pytest.mark.parametrize(
    ("body", "level"),
    [
        (b'{"ok": true, "ignored": false, "rated": [{"id": "R1", "sink": "trakt", "ok": false}]}', logmod.WARNING),
        (b'{"ok": true, "ignored": false, "rated": [{"id": "R1", "sink": "trakt", "ok": true}]}', logmod.INFO),
    ],
)
def test_a_rating_a_service_refused_is_a_warning(body, level, reporter_factory):
    """Routine lines reach a normal kodi.log only as warnings, and a refused rating needs the
    user to look at CrossWatch's log."""
    logmod.reset()
    levels: list[int] = []
    logmod.configure(
        log_dir=None, debug=False, sink=lambda msg, lvl: levels.append(lvl) if "reporter.rated" in msg else None
    )
    connection = FakeConnection(FakeResponse(200, body))
    reporter = reporter_factory("http://host/webhook/kodi", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event("rate"), DEVICE) is True
    assert levels == [level]
    logmod.reset()


@pytest.mark.parametrize("reason", ["no_matching_route", "no_rating_target", "invalid_rating", "unsupported_event"])
def test_an_ignored_rate_is_logged_with_its_reason_and_not_retried(reason, lines, reporter_factory):
    body = json.dumps({"ok": True, "ignored": True, "error": reason}).encode()
    connection = FakeConnection(FakeResponse(200, body))
    reporter = reporter_factory("http://host/webhook/kodi", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event("rate"), DEVICE) is False
    assert len(connection.requests) == 1
    assert any("reporter.rejected" in line and reason in line for line in lines)


def test_activity_not_recorded_is_not_delivery(lines, reporter_factory):
    connection = FakeConnection(FakeResponse(200, b'{"activity_recorded": false, "targets": []}'))
    reporter = reporter_factory("http://host/webhook/kodi?profile=tok", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event(), DEVICE) is False
    assert any("reporter.rejected" in line for line in lines)


def test_a_persistent_5xx_is_retried_then_given_up_on(lines, reporter_factory):
    connection = FakeConnection(FakeResponse(502, b"bad gateway"))
    reporter = reporter_factory("http://host/webhook/kodi?profile=tok", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event(), DEVICE) is False


def test_a_persistent_transport_failure_never_logs_the_token(lines, reporter_factory):
    connection = FakeConnection(raises=OSError("connection refused to http://host/webhook/kodi?profile=tok"))
    reporter = reporter_factory("http://host/webhook/kodi?profile=tok", connection_factory=lambda *a, **k: connection)
    assert reporter.report(_event(), DEVICE) is False
    assert any("reporter.failed" in line for line in lines)
    assert not any("tok" in line.split("<redacted>")[-1] and "profile=tok" in line for line in lines)


def test_a_failed_connection_is_dropped_so_the_retry_reconnects(reporter_factory):
    """Retry makes this one call, not two: the broken socket is dropped and the retry wins."""
    made: list[int] = []
    connections = [FakeConnection(raises=OSError("broken")), FakeConnection()]

    def factory(*args, **kwargs):
        made.append(1)
        return connections.pop(0)

    reporter = reporter_factory("http://host/webhook/kodi?profile=tok", connection_factory=factory)
    assert reporter.report(_event(), DEVICE) is True
    assert len(made) == 2, "the failed connection must be dropped, not reused"


def test_queue_delivers_submitted_events():
    delivered: list[PlaybackEvent] = []
    done = threading.Event()

    class Recorder:
        def report(self, event, device, deadline=None):
            delivered.append(event)
            done.set()
            return True

    sink: EventSink = Recorder()
    queue = ReporterQueue(sink, DEVICE, abort=threading.Event())
    assert queue.submit(_event()) is True
    assert done.wait(2.0)
    queue.stop()
    assert [e.event_id for e in delivered] == ["e-1"]


def test_queue_drops_rather_than_blocking_when_full(lines, reporter_factory):
    release = threading.Event()

    class Slow:
        def report(self, event, device, deadline=None):
            release.wait(1.0)
            return True

    queue = ReporterQueue(Slow(), DEVICE, abort=threading.Event(), maxsize=1)
    results = [queue.submit(_event()) for _ in range(6)]
    release.set()
    queue.stop()
    assert False in results
    assert any("reporter.dropped" in line for line in lines)


def test_a_sink_that_raises_does_not_kill_the_worker():
    delivered: list[str] = []
    done = threading.Event()

    class Flaky:
        def __init__(self):
            self.first = True

        def report(self, event, device, deadline=None):
            if self.first:
                self.first = False
                raise RuntimeError("boom")
            delivered.append(event.event_id)
            done.set()
            return True

    queue = ReporterQueue(Flaky(), DEVICE, abort=threading.Event())
    queue.submit(_event())
    queue.submit(_event())
    assert done.wait(2.0)
    queue.stop()
    assert delivered == ["e-1"]


def test_submit_after_stop_reports_failure_rather_than_pretending(lines, reporter_factory):
    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event())
    queue.stop()
    assert queue.submit(_event()) is False
    assert any("reporter.dropped" in line and "stopping" in line for line in lines)


def test_stop_drains_what_is_queued_before_returning():
    delivered: list[str] = []

    class Recorder:
        def report(self, event, device, deadline=None):
            delivered.append(event.event_id)
            return True

    queue = ReporterQueue(Recorder(), DEVICE, abort=threading.Event(), maxsize=10)
    for _ in range(5):
        queue.submit(_event())
    assert queue.stop(deadline=2.0) == 0
    assert len(delivered) == 5


def test_stop_is_idempotent():
    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event())
    assert queue.stop() == 0
    assert queue.stop() == 0


def test_stop_reports_what_it_could_not_deliver(lines, reporter_factory):
    release = threading.Event()

    class Slow:
        def report(self, event, device, deadline=None):
            release.wait(5.0)
            return True

    queue = ReporterQueue(Slow(), DEVICE, abort=threading.Event(), maxsize=10)
    for _ in range(5):
        queue.submit(_event())
    undelivered = queue.stop(deadline=0.2)
    release.set()
    assert undelivered > 0
    assert any("reporter.undelivered" in line for line in lines)


def test_a_4xx_is_never_retried(lines, reporter_factory):
    made: list[int] = []

    def factory(*args, **kwargs):
        made.append(1)
        return FakeConnection(FakeResponse(401, CROSSWATCH_401))

    assert reporter_factory("http://host/hook?token=tok", connection_factory=factory).report(_event(), DEVICE) is False
    assert len(made) == 1
    assert any("reporter.rejected" in line and "401" in line for line in lines)


@pytest.mark.parametrize(
    ("status", "body"), [(401, b"<html>Login</html>"), (403, b"<html>Forbidden</html>"), (302, b"")]
)
def test_a_live_event_a_proxy_turns_away_is_not_retried(status, body, lines, reporter_factory):
    """Live events keep the no-retry rule for any 4xx, whoever sent it."""
    made: list[int] = []

    def factory(*args, **kwargs):
        made.append(1)
        return FakeConnection(FakeResponse(status, body))

    assert reporter_factory("http://host/hook", connection_factory=factory).report(_event(), DEVICE) is False
    assert len(made) == 1
    failed = [line for line in lines if "reporter.failed" in line]
    assert len(failed) == 1 and f"status={status}" in failed[0] and "reason=not_crosswatch" in failed[0]


def test_a_5xx_is_retried_until_it_succeeds(reporter_factory):
    attempts = [FakeConnection(FakeResponse(503, b"busy")), FakeConnection()]
    reporter = reporter_factory("http://host/hook?token=tok", connection_factory=lambda *a, **k: attempts.pop(0))
    assert reporter.report(_event(), DEVICE) is True
    assert attempts == []


def test_a_lost_response_is_retried_rather_than_costing_the_event(lines, reporter_factory):
    """Retried on the CrossWatch maintainer's decision: his sinks absorb a duplicate.

    Scrobbles go to Trakt and Simkl's /scrobble/* endpoints, which dedupe server side and
    answer 409, and the media sinks set a watched flag, which is idempotent. So a second
    delivery is cheap and losing the event is not.
    """
    made: list[int] = []
    first = [True]

    class LostThenFine(FakeConnection):
        def getresponse(self):
            if first[0]:
                first[0] = False
                raise TimeoutError("read timed out")
            return FakeResponse()

    def factory(*args, **kwargs):
        made.append(1)
        return LostThenFine()

    assert reporter_factory("http://host/hook?token=tok", connection_factory=factory).report(_event(), DEVICE) is True
    assert len(made) == 2, "the retry must reconnect rather than reuse the broken socket"
    assert any("reporter.lost_response" in line for line in lines)


def test_a_lost_response_still_gives_up_inside_the_budget(lines, reporter_factory):
    """Retrying a lost response must not become unbounded."""

    class AlwaysLost(FakeConnection):
        def getresponse(self):
            raise TimeoutError("read timed out")

    reporter = reporter_factory("http://host/hook?token=tok", connection_factory=lambda *a, **k: AlwaysLost())
    assert reporter.report(_event(), DEVICE) is False
    assert any("reporter.gave_up" in line for line in lines)


def test_retry_gives_up_when_the_budget_cannot_pay_for_another_attempt(lines, reporter_factory):
    """The clock advances by the timeout per attempt, so the budget genuinely runs out."""
    attempts: list[int] = []

    def factory(*args, **kwargs):
        attempts.append(1)
        return FakeConnection(raises=OSError("refused"))

    reporter = reporter_factory(
        "http://host/hook?token=tok",
        connection_factory=factory,
        clock=itertools.count(0.0, 10.0).__next__,
    )
    assert reporter.report(_event(), DEVICE) is False
    assert 1 < len(attempts) < 20, f"bounded by the budget, got {len(attempts)} attempts"
    assert any("reporter.gave_up" in line and "budget_spent" in line for line in lines)


def test_the_backoff_never_sleeps_past_the_remaining_budget(reporter_factory):
    slept: list[float] = []

    def factory(*args, **kwargs):
        return FakeConnection(raises=OSError("refused"))

    reporter = reporter_factory(
        "http://host/hook?token=tok",
        connection_factory=factory,
        clock=itertools.count(0.0, 10.0).__next__,
        sleeper=lambda seconds: slept.append(seconds) or False,
    )
    reporter.report(_event(), DEVICE)
    assert slept, "at least one backoff"
    assert all(delay <= RETRY_BUDGET_SECONDS for delay in slept)


def test_an_abort_during_the_backoff_stops_the_retry_immediately(lines, reporter_factory):
    def factory(*args, **kwargs):
        return FakeConnection(raises=OSError("refused"))

    reporter = reporter_factory("http://host/hook?token=tok", connection_factory=factory, sleeper=lambda seconds: True)
    assert reporter.report(_event(), DEVICE) is False
    assert any("reporter.gave_up" in line and "aborted" in line for line in lines)


def test_the_real_abort_event_cuts_a_retry_short():
    """No injected sleeper: this is the only test that exercises the production wiring.

    self._sleep defaults to abort.wait, so a pre-set event makes every backoff return
    immediately. Deleting that wiring, or ReporterQueue.stop()'s set(), must fail here.
    """
    abort = threading.Event()
    abort.set()
    attempts: list[int] = []

    def factory(*args, **kwargs):
        attempts.append(1)
        return FakeConnection(raises=OSError("refused"))

    reporter = HttpReporter("http://host/hook?token=tok", token="tok", abort=abort, connection_factory=factory)
    started = time.monotonic()
    assert reporter.report(_event(), DEVICE) is False
    assert time.monotonic() - started < 1.0, "a set abort must not sleep"
    assert len(attempts) == 1


def test_stop_sets_the_abort_event_the_reporter_waits_on():
    abort = threading.Event()
    queue = ReporterQueue(LogReporter(), DEVICE, abort=abort)
    assert abort.is_set() is False
    queue.stop()
    assert abort.is_set() is True


def test_the_token_is_sent_as_a_header(reporter_factory):
    connection = FakeConnection()
    captured: dict[str, Any] = {}

    def request(method, path, body=None, headers=None):
        captured["headers"] = headers or {}

    connection.request = request  # type: ignore[method-assign]
    reporter_factory("http://host/hook?token=tok", connection_factory=lambda *a, **k: connection).report(
        _event(), DEVICE
    )
    assert captured["headers"]["X-CrossWatch-Token"] == "tok"


def test_the_header_comes_from_the_token_argument_not_the_query_string(reporter_factory):
    """The credential is passed in, never recovered by parsing the URL.

    The two values differ on purpose. Production always builds the query from the same token,
    so a test that used one value either way would pass whether the header was taken from the
    argument or scraped back out of the query string, and would prove nothing. A URL carrying
    an unrelated parameter first is the case a positional parser gets wrong.
    """
    connection = FakeConnection()
    captured: dict[str, Any] = {}

    def request(method, path, body=None, headers=None):
        captured["headers"] = headers or {}

    connection.request = request  # type: ignore[method-assign]
    reporter = reporter_factory(
        "http://host/hook?instance=living-room&token=from-the-url",
        token="from-the-argument",
        connection_factory=lambda *a, **k: connection,
    )
    reporter.report(_event(), DEVICE)
    assert captured["headers"]["X-CrossWatch-Token"] == "from-the-argument"


def test_a_reporter_cannot_be_built_without_an_abort_event():
    """The shutdown guarantee must not be optional.

    The type checker already enforces it; the runtime assertion is here so the property is
    visible to a reader of the tests rather than only to pyright.
    """
    with pytest.raises(TypeError):
        HttpReporter("http://host/hook")  # type: ignore[call-arg]


def test_no_token_means_no_token_header(reporter_factory):
    connection = FakeConnection()
    captured: dict[str, Any] = {}

    def request(method, path, body=None, headers=None):
        captured["headers"] = headers or {}

    connection.request = request  # type: ignore[method-assign]
    reporter_factory("http://host/hook", token="", connection_factory=lambda *a, **k: connection).report(
        _event(), DEVICE
    )
    assert "X-CrossWatch-Token" not in captured["headers"]


def test_the_log_reporter_accepts_a_ping(lines):
    ping = PingEvent(event_id="p-1", sent_at="2026-09-19T20:00:00Z", viewers=("anna", "bob"), pkc_skipped=2)
    assert LogReporter().report(ping, DEVICE) is True
    assert any("reporter.ping" in line and "viewers_count=2" in line for line in lines)


def test_the_log_reporter_keeps_names_out_of_a_ping_line(lines):
    ping = PingEvent(event_id="p-1", sent_at="2026-09-19T20:00:00Z", viewers=("anna",))
    LogReporter().report(ping, DEVICE)
    assert not any("anna" in line for line in lines)


def test_a_dropped_ping_logs_its_kind_rather_than_crashing(lines):
    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event())
    queue.stop()
    ping = PingEvent(event_id="p-1", sent_at="2026-09-19T20:00:00Z", viewers=())
    assert queue.submit(ping) is False
    assert any("reporter.dropped" in line and "event=ping" in line for line in lines)


def test_event_kind_names_both_shapes():
    assert event_kind(_event("stop")) == "stop"
    assert event_kind(PingEvent(event_id="p", sent_at="t", viewers=())) == "ping"


def test_the_server_version_is_not_judged(reporter_factory):
    """Only a CrossWatch with the add-on endpoint can accept an event, and that endpoint
    treats a missing percent as unknown; an older one answers 404. A version floor would
    guard nothing and go stale with every release number."""
    connection = FakeConnection(FakeResponse(200, b'{"ok": true, "crosswatch_version": "0.1.0"}'))
    reporter = reporter_factory(
        "http://host/webhook/kodiwatcher?token=tok", connection_factory=lambda *a, **k: connection
    )
    assert reporter.report(_event(), DEVICE) is True


def test_a_connection_opened_after_abort_uses_the_short_timeout():
    """Kodi kills the interpreter 5000ms after abort; a ten second socket cannot fit."""
    abort = threading.Event()
    abort.set()
    seen: list[float] = []

    def factory(scheme, host, port, timeout):
        seen.append(timeout)
        return FakeConnection()

    HttpReporter("http://host/hook", token="t", abort=abort, connection_factory=factory).report(_event(), DEVICE)
    assert seen == [SHUTDOWN_HTTP_TIMEOUT_SECONDS]


def test_an_event_after_abort_gets_the_short_timeout_even_after_a_normal_one():
    """Each attempt opens its own connection, so the timeout follows the abort state."""
    abort = threading.Event()
    seen: list[float] = []

    def factory(scheme, host, port, timeout):
        seen.append(timeout)
        return FakeConnection()

    reporter = HttpReporter("http://host/hook", token="t", abort=abort, connection_factory=factory)
    reporter.report(_event(), DEVICE)
    abort.set()
    reporter.report(_event(), DEVICE)
    assert seen == [HTTP_TIMEOUT_SECONDS, SHUTDOWN_HTTP_TIMEOUT_SECONDS]


class ClosingConnection:
    """A server that closes an idle keep-alive connection, like uvicorn after ~5 seconds.

    The first request on a connection works. Any later one raises on getresponse, which is
    what http.client does when the peer closed the socket before the write.
    """

    def __init__(self) -> None:
        self.requests = 0
        self.used = False
        self.closed = 0

    def request(self, method, path, body=None, headers=None):
        self.requests += 1

    def getresponse(self):
        if self.used:
            raise Exception("Remote end closed connection without response")
        self.used = True
        return FakeResponse()

    def close(self):
        self.closed += 1


def test_a_server_closing_an_idle_keepalive_is_retried_on_a_fresh_connection(lines, reporter_factory):
    """Found against a real CrossWatch: every event after the first was being dropped.

    uvicorn closes an idle keep-alive after about five seconds. Progress is sixty seconds
    apart and the ping five minutes, so the connection is always past that. The write lands
    on a closed socket, getresponse raises, and treating that as a delivery the server may
    have processed loses an event it never saw.
    """
    made: list[ClosingConnection] = []

    def factory(*a, **k):
        made.append(ClosingConnection())
        return made[-1]

    reporter = reporter_factory("http://host/hook?token=t", connection_factory=factory)
    assert reporter.report(_event(), DEVICE) is True
    assert reporter.report(_event(), DEVICE) is True, "the second event must not be dropped"
    assert len(made) == 2, "each event uses a fresh connection, never the closed one"
    assert not any("reporter.lost_response" in line for line in lines), (
        "a routine idle close must not read as a lost response on every event"
    )


def test_a_caller_deadline_bounds_the_retry(reporter_factory):
    """The queue passes how much of the event's freshness window is left, not a fresh budget."""
    now = [0.0]
    attempts: list[float] = []

    def factory(*args, **kwargs):
        attempts.append(now[0])
        return FakeConnection(raises=OSError("refused"))

    def sleeper(seconds: float) -> bool:
        now[0] += seconds
        return False

    reporter = reporter_factory("http://host/hook", connection_factory=factory, clock=lambda: now[0], sleeper=sleeper)
    assert reporter.report(_event(), DEVICE, deadline=30.0) is False
    assert attempts and max(attempts) <= 30.0


def test_a_deadline_already_passed_still_makes_one_attempt(reporter_factory):
    """An event handed over just inside its window deserves the one attempt it was queued for."""
    attempts: list[int] = []

    def factory(*args, **kwargs):
        attempts.append(1)
        return FakeConnection(raises=OSError("refused"))

    reporter = reporter_factory("http://host/hook", connection_factory=factory)
    assert reporter.report(_event(), DEVICE, deadline=-1.0) is False
    assert len(attempts) == 1


@pytest.mark.parametrize(
    ("response", "raises", "verdict"),
    [
        (FakeResponse(200), None, "accepted"),
        (FakeResponse(200, b'{"ok": true, "ignored": true}'), None, "refused"),
        (FakeResponse(401, CROSSWATCH_401), None, "refused"),
        (FakeResponse(200, b'{"ok": true, "ignored": true, "error": "invalid_payload"}'), None, "refused"),
        (FakeResponse(503, b"{}"), None, "unreachable"),
        (None, OSError("refused"), "unreachable"),
        (FakeResponse(401, b"<html>Login</html>"), None, "unreachable"),
        (FakeResponse(403, b"<html>Forbidden</html>"), None, "unreachable"),
        (FakeResponse(302, b""), None, "unreachable"),
        (FakeResponse(404, b"<html>Not found</html>"), None, "unreachable"),
        (FakeResponse(407, b"<html>Proxy auth</html>"), None, "unreachable"),
        (FakeResponse(429, b"slow down"), None, "unreachable"),
    ],
)
def test_send_once_reports_a_three_way_verdict(reporter_factory, response, raises, verdict):
    """The outbox has to tell a refusal, which ends an entry, from an outage, which defers it."""
    connection = FakeConnection(response, raises=raises)
    reporter = reporter_factory("http://host/hook", connection_factory=lambda *a, **k: connection)
    assert reporter.send_once({"event": "stop", "event_id": "e-1"}, "stop") == verdict


@pytest.mark.parametrize(
    "body",
    [b"<html>Login</html>", b"", b"not json", b"[1]", b'{"x": 1}', b"\xff\xfe"],
)
def test_a_200_that_is_not_a_crosswatch_reply_is_worth_retrying(body, lines, reporter_factory):
    """A proxy login page or a captive portal answers 200 too, and CrossWatch never saw the event."""
    connection = FakeConnection(FakeResponse(200, body))
    reporter = reporter_factory("http://host/hook", connection_factory=lambda *a, **k: connection)
    assert reporter.send_once({"event": "stop", "event_id": "e-1"}, "stop") == "unreachable"
    failed = [line for line in lines if "reporter.failed" in line]
    assert len(failed) == 1 and "reason=not_crosswatch" in failed[0] and "status=200" in failed[0]
    assert not any("reporter.posted" in line for line in lines)
    if body:
        assert body.decode("utf-8", "replace") not in failed[0]


@pytest.mark.parametrize(
    ("body", "verdict"),
    [
        (b'{"ok": true}', "accepted"),
        (b'{"ok": true, "ignored": false, "crosswatch_version": "0.13.3"}', "accepted"),
        (b'{"ok": true, "ignored": true, "error": "no_matching_route"}', "refused"),
    ],
)
def test_a_crosswatch_reply_is_judged_on_its_content(body, verdict, reporter_factory):
    connection = FakeConnection(FakeResponse(200, body))
    reporter = reporter_factory("http://host/hook", connection_factory=lambda *a, **k: connection)
    assert reporter.send_once({"event": "stop", "event_id": "e-1"}, "stop") == verdict


def test_a_live_event_answered_by_a_login_page_is_retried(reporter_factory):
    replies = iter([FakeResponse(200, b"<html>Login</html>"), FakeResponse(200, b'{"ok": true}')])
    made: list[FakeConnection] = []

    def factory(*args, **kwargs):
        made.append(FakeConnection(next(replies)))
        return made[-1]

    reporter = reporter_factory("http://host/hook", connection_factory=factory)
    assert reporter.report(_event(), DEVICE) is True
    assert len(made) == 2


def test_send_once_never_retries(reporter_factory):
    attempts: list[int] = []

    def factory(*args, **kwargs):
        attempts.append(1)
        return FakeConnection(FakeResponse(503, b"{}"))

    reporter = reporter_factory("http://host/hook", connection_factory=factory)
    reporter.send_once({"event": "stop"}, "stop")
    assert len(attempts) == 1


def test_send_once_posts_the_stored_body_unchanged(reporter_factory):
    """A replay must be byte-identical to the first send, event_id and sent_at included."""
    connection = FakeConnection()
    reporter = reporter_factory("http://host/hook", connection_factory=lambda *a, **k: connection)
    body = {"event": "stop", "event_id": "e-1", "sent_at": "2026-09-25T07:00:00Z"}
    reporter.send_once(body, "stop")
    assert json.loads(connection.requests[0][2]) == body


class Gate:
    """A sink that holds its first event until released, so a test can queue behind it."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.started = threading.Event()
        self.delivered: list[str] = []
        self.deadlines: list[float | None] = []

    def report(self, event, device, deadline=None):
        if not self.delivered:
            self.started.set()
            self.release.wait(2.0)
        self.delivered.append(event.event_id)
        self.deadlines.append(deadline)
        return True


def _queued(sink, clock, *events: Event) -> ReporterQueue:
    """Submit a blocker, wait until the worker holds it, then queue the rest behind it."""
    queue = ReporterQueue(sink, DEVICE, abort=threading.Event(), clock=clock)
    queue.submit(replace(_event("start"), event_id="blocker", session_id="other"))
    assert sink.started.wait(2.0)
    for event in events:
        queue.submit(event)
    return queue


def test_an_event_older_than_the_window_is_dropped_not_sent(debug_log):
    now = [0.0]
    sink = Gate()
    queue = _queued(sink, lambda: now[0], replace(_event("progress"), event_id="late"))
    now[0] = RETRY_BUDGET_SECONDS + 1
    sink.release.set()
    queue.stop(deadline=2.0)
    assert sink.delivered == ["blocker"]
    assert "reporter.expired | event=progress" in debug_log()


def test_the_deadline_is_the_end_of_the_window_from_hand_over():
    now = [5.0]
    sink = Gate()
    queue = _queued(sink, lambda: now[0], replace(_event("progress"), event_id="p"))
    now[0] = 50.0
    sink.release.set()
    queue.stop(deadline=2.0)
    assert sink.deadlines[1] == 5.0 + RETRY_BUDGET_SECONDS


def test_a_queued_progress_is_dropped_when_a_newer_event_for_its_session_exists(debug_log):
    sink = Gate()
    queue = _queued(
        sink,
        time.monotonic,
        replace(_event("progress"), event_id="p1"),
        replace(_event("progress"), event_id="p2"),
        replace(_event("stop"), event_id="stop"),
    )
    sink.release.set()
    queue.stop(deadline=2.0)
    assert sink.delivered == ["blocker", "stop"]
    assert debug_log().count("reporter.superseded | event=progress") == 2


def test_only_progress_is_ever_superseded():
    sink = Gate()
    queue = _queued(
        sink,
        time.monotonic,
        replace(_event("pause"), event_id="pause"),
        replace(_event("resume"), event_id="resume"),
        replace(_event("stop"), event_id="stop"),
    )
    sink.release.set()
    queue.stop(deadline=2.0)
    assert sink.delivered == ["blocker", "pause", "resume", "stop"]


def test_another_sessions_event_does_not_supersede_a_progress():
    sink = Gate()
    queue = _queued(
        sink,
        time.monotonic,
        replace(_event("progress"), event_id="p", session_id="s-1"),
        replace(_event("progress"), event_id="q", session_id="s-2"),
    )
    sink.release.set()
    queue.stop(deadline=2.0)
    assert sink.delivered == ["blocker", "p", "q"]


def _store(tmp_path, mono=None) -> Outbox:
    store = Outbox(
        str(tmp_path / "outbox.json"),
        config_fingerprint("tok"),
        clock=mono or time.monotonic,
    )
    store.load()
    return store


def _watched(event_id: str = "w-1") -> PlaybackEvent:
    return replace(_event("stop"), event_id=event_id, completes_watch=True)


def test_a_completed_watch_is_on_disk_before_the_first_attempt(tmp_path):
    store = _store(tmp_path)
    seen: list[int] = []

    class Checking:
        def report(self, event, device, deadline=None):
            seen.append(store.pending())
            return True

    queue = ReporterQueue(
        Checking(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "accepted")
    )
    queue.submit(_watched())
    queue.stop(deadline=2.0)
    assert seen == [1]


def test_a_completed_watch_accepted_live_leaves_the_outbox(tmp_path):
    store = _store(tmp_path)
    queue = ReporterQueue(
        LogReporter(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "accepted")
    )
    queue.submit(_watched())
    queue.stop(deadline=2.0)
    assert store.pending() == 0


def test_a_completed_watch_that_fails_live_stays_in_the_outbox(tmp_path):
    store = _store(tmp_path)

    class Down:
        def report(self, event, device, deadline=None):
            return False

    queue = ReporterQueue(Down(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "unreachable"))
    queue.submit(_watched())
    queue.stop(deadline=2.0)
    assert store.pending() == 1


def _rated(event_id: str = "r-1") -> PlaybackEvent:
    return replace(
        _event("rate"),
        event_id=event_id,
        rating=8,
        viewers_source=None,
        position_ms=None,
        duration_ms=None,
        percent=None,
    )


def test_a_rate_is_on_disk_before_the_first_attempt(tmp_path):
    store = _store(tmp_path)
    seen: list[int] = []

    class Checking:
        def report(self, event, device, deadline=None):
            seen.append(store.pending())
            return True

    queue = ReporterQueue(
        Checking(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "accepted")
    )
    queue.submit(_rated())
    queue.stop(deadline=2.0)
    assert seen == [1]
    assert store.pending() == 0


def test_a_rate_is_stored_under_its_own_kind(tmp_path):
    store = _store(tmp_path)

    class Down:
        def report(self, event, device, deadline=None):
            return False

    queue = ReporterQueue(Down(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "unreachable"))
    queue.submit(_rated())
    queue.stop(deadline=2.0)
    assert '"kind": "rate"' in (tmp_path / "outbox.json").read_text(encoding="utf-8")


def test_a_stored_rate_replays_with_its_original_body(tmp_path):
    _store(tmp_path).add(_body_of(_rated()), "rate")
    store = _store(tmp_path)
    sent: list[tuple[dict, str]] = []
    done = threading.Event()

    def send(body, kind):
        sent.append((body, kind))
        done.set()
        return "accepted"

    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, send))
    assert done.wait(2.0)
    queue.stop(deadline=2.0)
    assert sent == [({**_body_of(_rated()), "replayed": True}, "rate")]


def test_a_rate_leaves_no_session_behind_in_the_latest_table():
    sink = Gate()
    queue = _queued(sink, time.monotonic, replace(_event("stop"), event_id="stop"), replace(_rated(), event_id="rate"))
    sink.release.set()
    queue.stop(deadline=2.0)
    assert sink.delivered == ["blocker", "stop", "rate"]
    assert "s-1" not in queue._latest


def test_any_other_event_is_never_stored(tmp_path):
    store = _store(tmp_path)
    queue = ReporterQueue(
        LogReporter(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "accepted")
    )
    queue.submit(_event("stop"))
    queue.submit(replace(_event("progress"), completes_watch=True))
    queue.stop(deadline=2.0)
    assert (tmp_path / "outbox.json").exists() is False


def _idle_queue(tmp_path, verdict: Verdict) -> tuple[Outbox, list[dict]]:
    """A leftover entry from a previous run, and an idle queue that should pick it up."""
    _store(tmp_path).add(_body_of(_watched()), "stop")
    store = _store(tmp_path)
    sent: list[dict] = []
    done = threading.Event()

    def send(body, kind):
        sent.append(body)
        done.set()
        return verdict

    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, send))
    assert done.wait(2.0)
    queue.stop(deadline=2.0)
    return store, sent


def _body_of(event: PlaybackEvent) -> dict:
    return build_payload(event, DEVICE)


def test_an_idle_queue_delivers_a_leftover_watch_with_its_original_body(tmp_path):
    """Original event_id and sent_at, plus the flag that tells CrossWatch it came off disk."""
    store, sent = _idle_queue(tmp_path, "accepted")
    assert sent == [{**_body_of(_watched()), "replayed": True}]
    assert store.pending() == 0


def test_the_stored_copy_never_carries_the_replayed_flag(tmp_path):
    """Added at send time, so the file keeps exactly the payload that was built."""
    _idle_queue(tmp_path, "unreachable")
    assert "replayed" not in (tmp_path / "outbox.json").read_text(encoding="utf-8")


def test_a_stop_delivered_live_is_not_marked_replayed(tmp_path):
    sent: list[dict] = []

    class Recorder:
        def report(self, event, device, deadline=None):
            sent.append(build_payload(event, device))
            return True

    queue = ReporterQueue(
        Recorder(), DEVICE, abort=threading.Event(), outbox=OutboxLane(_store(tmp_path), lambda b, k: "accepted")
    )
    queue.submit(_watched())
    queue.stop(deadline=2.0)
    assert len(sent) == 1 and "replayed" not in sent[0]


def test_a_refused_leftover_watch_is_dropped(tmp_path):
    store, _ = _idle_queue(tmp_path, "refused")
    assert store.pending() == 0


def test_an_unreachable_leftover_watch_is_kept_and_not_retried_at_once(tmp_path):
    store, sent = _idle_queue(tmp_path, "unreachable")
    assert store.pending() == 1
    assert len(sent) == 1, "deferred for an interval, not hammered every idle poll"


def test_a_leftover_watch_answered_by_a_login_page_stays_until_crosswatch_takes_it(tmp_path, reporter_factory):
    """The page answers 200, so counting it as delivered would delete the watch from disk."""
    store = Outbox(str(tmp_path / "outbox.json"), config_fingerprint("tok"), retry_interval=0.0)
    store.load()
    store.add(_body_of(_watched()), "stop")
    replies = iter([FakeResponse(200, b"<html>Login</html>"), FakeResponse(200, b'{"ok": true}')])
    pending_after: list[int] = []
    done = threading.Event()

    def factory(*args, **kwargs):
        if pending_after:
            done.set()
        pending_after.append(store.pending())
        return FakeConnection(next(replies, FakeResponse()))

    reporter = reporter_factory("http://host/hook", connection_factory=factory)
    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, reporter.send_once))
    assert done.wait(2.0)
    queue.stop(deadline=2.0)
    assert pending_after[:2] == [1, 1], "still on disk when the second attempt went out"
    assert store.pending() == 0


@pytest.mark.parametrize(
    ("status", "body", "pending"),
    [
        (401, b"<html>Login</html>", 1),
        (403, b"<html>Forbidden</html>", 1),
        (302, b"", 1),
        (404, b"<html>Not found</html>", 1),
        (401, CROSSWATCH_401, 0),
        (200, b'{"ok": true, "ignored": true, "error": "no_matching_route"}', 0),
    ],
)
def test_only_crosswatch_itself_can_refuse_a_leftover_watch(status, body, pending, tmp_path, reporter_factory):
    """A proxy in front of CrossWatch answers 4xx and 3xx of its own, which say nothing about the watch."""
    _store(tmp_path).add(_body_of(_watched()), "stop")
    store = _store(tmp_path)
    done = threading.Event()

    def factory(*args, **kwargs):
        done.set()
        return FakeConnection(FakeResponse(status, body))

    reporter = reporter_factory("http://host/hook", connection_factory=factory)
    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, reporter.send_once))
    assert done.wait(2.0)
    queue.stop(deadline=2.0)
    assert store.pending() == pending


def test_the_outbox_is_not_attempted_once_stopping(tmp_path):
    _store(tmp_path).add(_body_of(_watched()), "stop")
    store = _store(tmp_path)
    sent: list[dict] = []
    abort = threading.Event()
    abort.set()
    queue = ReporterQueue(
        LogReporter(), DEVICE, abort=abort, outbox=OutboxLane(store, lambda b, k: sent.append(b) or "accepted")
    )
    time.sleep(0.5)
    queue.stop(deadline=1.0)
    assert sent == []


def test_stop_reports_watches_left_on_disk(tmp_path, lines):
    store = _store(tmp_path)

    class Down:
        def report(self, event, device, deadline=None):
            return False

    queue = ReporterQueue(Down(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "unreachable"))
    queue.submit(_watched())
    queue.stop(deadline=2.0)
    assert any("reporter.outbox_pending" in line and "count=1" in line for line in lines)


PING = PingEvent(event_id="p-1", sent_at="2026-10-06T20:00:00Z", viewers=())


def _replying(body: bytes):
    return lambda *a, **k: FakeConnection(FakeResponse(200, body))


def test_a_ping_reply_hands_its_instance_name_on(reporter_factory):
    seen: list[str] = []
    reporter = reporter_factory(
        "http://host/hook",
        connection_factory=_replying(b'{"ok": true, "instance": " Living room ", "routes": []}'),
        on_instance=seen.append,
    )
    assert reporter.report(PING, DEVICE) is True
    assert seen == ["Living room"]


@pytest.mark.parametrize("body", [b'{"ok": true}', b'{"ok": true, "instance": ""}', b'{"ok": true, "instance": 7}'])
def test_a_ping_reply_without_a_usable_instance_hands_nothing_on(reporter_factory, body):
    seen: list[str] = []
    reporter = reporter_factory("http://host/hook", connection_factory=_replying(body), on_instance=seen.append)
    assert reporter.report(PING, DEVICE) is True
    assert seen == []


def test_only_a_ping_reply_is_read_for_the_instance(reporter_factory):
    seen: list[str] = []
    reporter = reporter_factory(
        "http://host/hook",
        connection_factory=_replying(b'{"ok": true, "instance": "Living room"}'),
        on_instance=seen.append,
    )
    reporter.report(_event("start"), DEVICE)
    assert seen == []


def test_a_failing_instance_callback_does_not_fail_the_delivery(lines, reporter_factory):
    def broken(instance: str) -> None:
        raise RuntimeError("settings unavailable")

    reporter = reporter_factory(
        "http://host/hook", connection_factory=_replying(b'{"ok": true, "instance": "Living room"}'), on_instance=broken
    )
    assert reporter.report(PING, DEVICE) is True
    assert any("reporter.instance_not_noted" in line for line in lines)


def test_after_replace_the_next_event_goes_to_the_new_sink():
    old, new = Gate(), Gate()
    new.release.set()
    queue = _queued(old, time.monotonic)
    queue.replace(new, None)
    queue.submit(replace(_event("start"), event_id="after"))
    old.release.set()
    queue.stop(deadline=2.0)
    # The blocker was in flight at the swap and finished against the old sink.
    assert old.delivered == ["blocker"]
    assert new.delivered == ["after"]


def test_an_event_queued_before_replace_goes_to_the_new_sink_not_dropped():
    old, new = Gate(), Gate()
    new.release.set()
    queue = _queued(old, time.monotonic, replace(_event("start"), event_id="queued"))
    queue.replace(new, None)
    old.release.set()
    queue.stop(deadline=2.0)
    assert new.delivered == ["queued"]


def test_replace_swaps_the_outbox_lane_with_the_sink(tmp_path):
    store = _store(tmp_path)
    queue = ReporterQueue(LogReporter(), DEVICE, abort=threading.Event())
    queue.submit(_watched("before"))
    queue.replace(LogReporter(), OutboxLane(store, lambda b, k: "unreachable"))
    queue.submit(_watched("after"))
    queue.stop(deadline=2.0)
    # Only the watch handed over once a lane existed was kept, and the live send then
    # delivered it, so the lane removed it again.
    assert store.pending() == 0
    assert (tmp_path / "outbox.json").exists()


def test_replace_back_to_no_lane_stops_storing(tmp_path):
    store = _store(tmp_path)

    class Down:
        def report(self, event, device, deadline=None):
            return False

    queue = ReporterQueue(Down(), DEVICE, abort=threading.Event(), outbox=OutboxLane(store, lambda b, k: "unreachable"))
    queue.replace(LogReporter(), None)
    queue.submit(_watched())
    queue.stop(deadline=2.0)
    assert store.pending() == 0


def test_a_ping_reply_hands_its_route_facts_on(reporter_factory):
    from resources.lib.routes import RouteFacts

    seen: list = []
    reporter = reporter_factory(
        "http://host/hook",
        connection_factory=_replying(b'{"ok": true, "routes": [{"label": "Trakt A", "viewers": ["anna"]}]}'),
        on_routes=seen.append,
    )
    ping = PingEvent(event_id="p-2", sent_at="2026-10-06T20:00:00Z", viewers=("anna", "bob"))
    assert reporter.report(ping, DEVICE) is True
    assert seen == [RouteFacts(count=1, accepted=frozenset({"anna"}), asked=frozenset({"anna", "bob"}))]


def test_a_ping_reply_without_routes_hands_no_route_facts_on(reporter_factory):
    seen: list = []
    reporter = reporter_factory(
        "http://host/hook", connection_factory=_replying(b'{"ok": true}'), on_routes=seen.append
    )
    assert reporter.report(PING, DEVICE) is True
    assert seen == []


def test_a_failing_route_callback_does_not_fail_the_delivery(reporter_factory):
    def broken(facts) -> None:
        raise RuntimeError("disk full")

    reporter = reporter_factory(
        "http://host/hook", connection_factory=_replying(b'{"ok": true, "routes": []}'), on_routes=broken
    )
    assert reporter.report(PING, DEVICE) is True


# -- library sync's ping reply ------------------------------------------------------------

TICKET = PingTicket(sent_at=5.0, epochs={"kv-1": 2}, connection=connection_id("http://host/hook"))
SYNC_PING = replace(PING, library_sync={"version": 1, "enabled": True, "viewers": []}, ticket=TICKET)


def _sync_seen(reporter_factory, status: int, body: bytes, event: Event = SYNC_PING):
    seen: list[tuple[Any, Any]] = []
    reporter = reporter_factory(
        "http://host/hook",
        connection_factory=lambda *a, **k: FakeConnection(FakeResponse(status, body)),
        on_library_sync=lambda block, ticket: seen.append((block, ticket)),
    )
    delivered = reporter.report(event, DEVICE)
    return delivered, seen


def test_ping_ticket_returned_with_reply(reporter_factory):
    block = {"version": 1, "enabled": True, "viewers": [], "queue_pending": 0}
    delivered, seen = _sync_seen(reporter_factory, 200, json.dumps({"ok": True, "library_sync": block}).encode())
    assert delivered is True
    assert seen == [(block, TICKET)]


def test_ignored_ping_reply_reaches_sync(reporter_factory):
    """CrossWatch answers ignored: true with the watcher off and still carries the block."""
    block = {"version": 1, "enabled": False, "reason": "not_sync_device", "viewers": [], "queue_pending": 0}
    body = {"ok": True, "ignored": True, "error": "watcher_disabled", "library_sync": block}
    delivered, seen = _sync_seen(reporter_factory, 200, json.dumps(body).encode())
    assert delivered is False
    assert seen == [(block, TICKET)]


def test_ping_reply_without_block_reports_none(reporter_factory):
    _, seen = _sync_seen(reporter_factory, 200, b'{"ok": true, "library_sync": "junk"}')
    assert seen == [(None, TICKET)]


def test_4xx_ping_reply_reports_none(reporter_factory):
    delivered, seen = _sync_seen(reporter_factory, 401, CROSSWATCH_401)
    assert delivered is False
    assert seen == [(None, TICKET)]


@pytest.mark.parametrize(("status", "body"), [(200, b"<html>login</html>"), (403, b"<html>denied</html>"), (302, b"")])
def test_a_reply_not_from_crosswatch_reports_nothing(reporter_factory, status, body):
    _, seen = _sync_seen(reporter_factory, status, body)
    assert seen == []


def test_only_a_ping_reply_reaches_sync(reporter_factory):
    _, seen = _sync_seen(reporter_factory, 200, b'{"ok": true, "library_sync": {"version": 1}}', event=_event("start"))
    assert seen == []


class _Recording(FakeConnection):
    sent: list[dict[str, Any]] = []

    def request(self, method, path, body=None, headers=None):
        _Recording.sent.append(json.loads(body))
        return super().request(method, path, body=body, headers=headers)


@pytest.mark.parametrize(
    "ticket",
    [replace(TICKET, connection=connection_id("http://old-server/hook")), None],
)
def test_a_block_built_for_another_pairing_is_not_sent(reporter_factory, ticket):
    """The queue sends what it holds to the server paired when an event is taken."""
    _Recording.sent = []
    seen: list[tuple[Any, Any]] = []
    reporter = reporter_factory(
        "http://host/hook",
        connection_factory=lambda *a, **k: _Recording(
            FakeResponse(200, b'{"ok": true, "library_sync": {"version": 1}}')
        ),
        on_library_sync=lambda block, t: seen.append((block, t)),
    )
    assert reporter.report(replace(SYNC_PING, ticket=ticket), DEVICE) is True
    assert "library_sync" not in _Recording.sent[0]
    assert seen == [({"version": 1}, None)]


def test_a_block_for_this_pairing_is_sent(reporter_factory):
    _Recording.sent = []
    reporter = reporter_factory(
        "http://host/hook/", connection_factory=lambda *a, **k: _Recording(FakeResponse(200, b'{"ok": true}'))
    )
    reporter.report(SYNC_PING, DEVICE)
    assert _Recording.sent[0]["library_sync"] == SYNC_PING.library_sync


def test_a_failing_sync_callback_does_not_fail_the_delivery(lines, reporter_factory):
    def broken(block, ticket) -> None:
        raise RuntimeError("engine gone")

    reporter = reporter_factory(
        "http://host/hook", connection_factory=_replying(b'{"ok": true}'), on_library_sync=broken
    )
    assert reporter.report(SYNC_PING, DEVICE) is True
    assert any("reporter.library_sync_not_noted" in line for line in lines)


def test_the_block_goes_out_on_the_wire():
    body = build_payload(SYNC_PING, DEVICE)
    assert body["library_sync"] == {"version": 1, "enabled": True, "viewers": []}
    assert "ticket" not in json.dumps(body)


def test_a_ping_without_block_sends_none():
    assert "library_sync" not in build_payload(PING, DEVICE)


class _DeviceSink:
    def __init__(self) -> None:
        self.devices: list[str] = []
        self.done = threading.Event()

    def report(self, event, device, deadline=None):
        self.devices.append(device.id)
        self.done.set()
        return True


def test_set_device_sends_under_the_new_id():
    sink = _DeviceSink()
    queue = ReporterQueue(sink, DEVICE, abort=threading.Event())
    try:
        queue.set_device(Device(id="htpc-2", name="Living room"))
        assert queue.device.id == "htpc-2"
        queue.submit(_event("start"))
        assert sink.done.wait(2.0)
        assert sink.devices == ["htpc-2"]
    finally:
        queue.stop(deadline=0.5)
