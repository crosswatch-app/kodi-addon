from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from resources.lib.config import KEY_SYNC_STATE, Settings
from resources.lib.constants import SYNC_LINE_NOT_SET_UP, SYNC_LINE_ON, SYNC_LINE_STOPPED
from resources.lib.playlist_index import PlaylistIndex
from resources.lib.service.sync_hooks import SyncHooks
from resources.lib.sync.constants import FAILING_NOTICE_SECONDS, PLAYBACK_QUIET_SECONDS, RATING_SCAN_SECONDS
from resources.lib.sync.files import StartedFile, stop_started, write_started
from resources.lib.sync.local import FileIndex, MarkGate, PersonBuffer, RecentPlays, file_signature
from resources.lib.sync.ownership import IndexSnapshot
from resources.lib.sync.reply import connection_id
from resources.lib.sync.writer import OwnWrites
from tests.fakes import FakeKodi

URL = "http://nas:8787/webhook/kodiwatcher"
# The fake Kodi behind each SyncHooks, for a test that changes Kodi's answers midway.
KODIS: dict[int, FakeKodi] = {}


@dataclass
class EngineSpy:
    server_backed_rows: frozenset[tuple[str, int]] = frozenset()
    since: float | None = None
    failed_at: float = 0.0
    stopped: bool = False
    calls: list[tuple[str, Any]] = field(default_factory=list)

    def failing_since(self, quiet_since: float) -> float | None:
        return self.since if self.stopped or self.failed_at >= quiet_since else None

    def _note(self, name: str, value: Any = None) -> None:
        self.calls.append((name, value))

    def on_settings(self, settings: Settings) -> None:
        self._note("on_settings", settings)

    def on_scan(self, active: bool, at: float | None = None) -> None:
        self._note("on_scan", active)

    def on_viewers(self, at: float) -> None:
        self._note("on_viewers", at)

    def on_quiet(self, quiet: bool) -> None:
        self._note("on_quiet", quiet)

    def on_window(self, open_: bool) -> None:
        self._note("on_window", open_)

    def on_wake(self) -> None:
        self._note("on_wake")

    def on_request(self) -> None:
        self._note("on_request")

    def on_snapshot(self, snapshot: IndexSnapshot) -> None:
        self._note("on_snapshot", snapshot)


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def _hooks(tmp_path, scanning: bool = False, started: bool = True):
    path = str(tmp_path / "started.json")
    if started:
        write_started(path, StartedFile(connection=connection_id(URL), start_id="s"))
    kodi = FakeKodi(rpc_handlers={"XBMC.GetInfoBooleans": lambda p: {"Library.IsScanningVideo": scanning}})
    engine, clock, buffer, files = EngineSpy(), Clock(), PersonBuffer(), FileIndex()
    files.replace({("movie", 3): "/m/3.mkv"}, files.generation())
    plays = RecentPlays()
    hooks = SyncHooks(kodi=kodi, engine=engine, own=OwnWrites(), plays=plays, files=files,
                      gate=MarkGate(path, file_signature), buffer=buffer, clock=clock, utc_now=lambda: "T")  # fmt: skip
    hooks.on_settings(Settings(webhook_base_url=URL, webhook_token="t"))
    KODIS[id(hooks)] = kodi
    return hooks, engine, clock, buffer, plays, files


def _mark(kodi_id: int = 3, playcount: int = 1) -> str:
    return json.dumps({"item": {"id": kodi_id, "type": "movie"}, "playcount": playcount})


def test_person_mark_buffered_with_its_file(tmp_path):
    hooks, _, _, buffer, _, _ = _hooks(tmp_path)
    hooks.on_notification("VideoLibrary.OnUpdate", _mark())
    [record] = buffer._records
    assert (record.kind, record.kodi_id, record.file, record.playcount, record.at) == ("movie", 3, "/m/3.mkv", 1, "T")


def test_playback_update_is_not_buffered(tmp_path):
    hooks, _, clock, buffer, plays, _ = _hooks(tmp_path)
    plays.started("movie", 3, 0, clock.now)
    hooks.on_notification("VideoLibrary.OnUpdate", _mark())
    assert len(buffer) == 0


def test_marks_ignored_before_start(tmp_path):
    hooks, _, _, buffer, _, _ = _hooks(tmp_path, started=False)
    hooks.on_notification("VideoLibrary.OnUpdate", _mark())
    assert len(buffer) == 0


def test_scan_counted_and_clamped(tmp_path):
    hooks, engine, _, buffer, _, _ = _hooks(tmp_path)
    hooks.on_notification("VideoLibrary.OnScanStarted", "")
    hooks.on_notification("VideoLibrary.OnCleanStarted", "")
    hooks.on_notification("VideoLibrary.OnCleanFinished", "")
    hooks.on_notification("VideoLibrary.OnUpdate", _mark())
    assert len(buffer) == 0  # still scanning
    hooks.on_notification("VideoLibrary.OnScanFinished", "")
    hooks.on_notification("VideoLibrary.OnScanFinished", "")
    scans = [v for n, v in engine.calls if n == "on_scan"]
    assert scans == [True, True, False]


def test_onremove_updates_files_at_once(tmp_path):
    hooks, _, _, _, _, files = _hooks(tmp_path)
    hooks.on_notification("VideoLibrary.OnRemove", json.dumps({"id": 3, "type": "movie"}))
    assert files.file("movie", 3) == ""


def test_viewer_change_noted_after_the_first_look(tmp_path):
    seen = {"sig": 1}
    told = []
    hooks, engine, clock, _, _, _ = _hooks(tmp_path)
    hooks._viewers = lambda: seen["sig"]
    hooks._on_viewers_changed = lambda: told.append(1)
    snapshot = IndexSnapshot(index=None, built_at=0.0, invalidated_at=0.0, viewers=())
    hooks.tick(playing=False, snapshot=snapshot)
    seen["sig"] = 2
    hooks.tick(playing=False, snapshot=snapshot)
    assert told == [1] and [n for n, _ in engine.calls].count("on_viewers") == 1


def test_later_resync_never_raises_the_scan_count(tmp_path):
    hooks, engine, clock, _, _, _ = _hooks(tmp_path)
    snapshot = IndexSnapshot(index=None, built_at=0.0, invalidated_at=0.0, viewers=())
    hooks.tick(playing=False, snapshot=snapshot)
    KODIS[id(hooks)].rpc_handlers["XBMC.GetInfoBooleans"] = lambda p: {"Library.IsScanningVideo": True}
    clock.now += RATING_SCAN_SECONDS
    hooks.tick(playing=False, snapshot=snapshot)
    assert [v for n, v in engine.calls if n == "on_scan"] == []


def test_wake_and_unrelated_notifications(tmp_path):
    hooks, engine, _, _, _, _ = _hooks(tmp_path)
    hooks.on_notification("System.OnWake", "")
    hooks.on_notification("Player.OnPlay", "{}")
    hooks.on_notification("VideoLibrary.OnUpdate", "not json")
    assert [n for n, _ in engine.calls if n != "on_settings"] == ["on_wake"]


def test_quiet_only_a_while_after_playback(tmp_path):
    hooks, engine, clock, _, _, _ = _hooks(tmp_path)
    snapshot = IndexSnapshot(index=PlaylistIndex(), built_at=1.0, invalidated_at=0.0, viewers=())
    hooks.tick(playing=True, snapshot=snapshot)
    clock.now += 1
    hooks.tick(playing=False, snapshot=snapshot)
    clock.now += PLAYBACK_QUIET_SECONDS
    hooks.tick(playing=False, snapshot=snapshot)
    assert [v for n, v in engine.calls if n == "on_quiet"] == [False, True]
    assert [n for n, _ in engine.calls].count("on_snapshot") == 1


def test_scan_state_seeded_from_kodi_at_start(tmp_path):
    hooks, engine, clock, _, _, _ = _hooks(tmp_path, scanning=True)
    snapshot = IndexSnapshot(index=None, built_at=0.0, invalidated_at=0.0, viewers=())
    hooks.tick(playing=False, snapshot=snapshot)
    assert ("on_scan", True) in engine.calls
    # Resynced later: a lost end notification doesn't keep it scanning.
    KODIS[id(hooks)].rpc_handlers["XBMC.GetInfoBooleans"] = lambda p: {"Library.IsScanningVideo": False}
    clock.now += RATING_SCAN_SECONDS
    hooks.tick(playing=False, snapshot=snapshot)
    assert [v for n, v in engine.calls if n == "on_scan"] == [True, False]


def test_a_script_file_change_tells_the_engine_after_the_first_look(tmp_path):
    seen: dict[str, object] = {"sig": (None, None)}
    hooks, engine, _, _, _, _ = _hooks(tmp_path)
    hooks._script_files = lambda: seen["sig"]
    snapshot = IndexSnapshot(index=None, built_at=0.0, invalidated_at=0.0, viewers=())
    # The engine reads both files when it starts: what was there then is no news.
    hooks.tick(playing=False, snapshot=snapshot)
    assert ("on_request", None) not in engine.calls
    # Start writes the started file; a status screen choice the requests file.
    seen["sig"] = ((1, 2, 3), None)
    before = len(engine.calls)
    hooks.tick(playing=False, snapshot=snapshot)
    hooks.tick(playing=False, snapshot=snapshot)
    told = [n for n, _ in engine.calls[before:] if n in ("on_settings", "on_request")]
    # The settings first: the engine reads the started file with them.
    assert told == ["on_settings", "on_request"]


def test_window_forwarded(tmp_path):
    hooks, engine, _, _, _, _ = _hooks(tmp_path)
    hooks.on_window(True)
    assert ("on_window", True) in engine.calls


def _line_hooks(tmp_path):
    path = str(tmp_path / "started.json")
    kodi = FakeKodi(rpc_handlers={"XBMC.GetInfoBooleans": lambda p: {"Library.IsScanningVideo": False}})
    engine, pings = EngineSpy(), []
    hooks = SyncHooks(kodi=kodi, engine=engine, own=OwnWrites(), plays=RecentPlays(), files=FileIndex(),
                      gate=MarkGate(path, file_signature), buffer=PersonBuffer(), clock=Clock(), utc_now=lambda: "T",
                      script_files=lambda: file_signature(path), started_path=path, device_id=lambda: "box",
                      ping_now=lambda: pings.append(1))  # fmt: skip
    return hooks, kodi, path, pings


def test_the_sync_line_follows_the_started_file_and_pings_on_a_change(tmp_path):
    hooks, kodi, path, pings = _line_hooks(tmp_path)
    snapshot = IndexSnapshot(index=None, built_at=0.0, invalidated_at=0.0, viewers=())
    hooks.on_settings(Settings(webhook_base_url=URL, webhook_token="t"))
    hooks.tick(playing=False, snapshot=snapshot)
    assert kodi.settings[KEY_SYNC_STATE] == f"#{SYNC_LINE_NOT_SET_UP}"
    write_started(path, StartedFile(connection=connection_id(URL), start_id="s"))
    hooks.tick(playing=False, snapshot=snapshot)
    assert kodi.settings[KEY_SYNC_STATE] == f"#{SYNC_LINE_ON}"
    assert stop_started(path)
    hooks.tick(playing=False, snapshot=snapshot)
    assert kodi.settings[KEY_SYNC_STATE] == f"#{SYNC_LINE_STOPPED}"
    assert len(pings) == 2


def test_the_sync_line_is_put_back_after_an_old_settings_copy(tmp_path):
    hooks, kodi, path, _ = _line_hooks(tmp_path)
    write_started(path, StartedFile(connection=connection_id(URL), start_id="s"))
    settings = Settings(webhook_base_url=URL, webhook_token="t")
    hooks.on_settings(settings)
    kodi.settings[KEY_SYNC_STATE] = "Not set up"
    hooks.on_settings(settings)
    assert kodi.settings[KEY_SYNC_STATE] == f"#{SYNC_LINE_ON}"


def _failing_hooks(tmp_path):
    """Hooks on a device where sync runs, quiet since the first tick."""
    path = str(tmp_path / "started.json")
    write_started(path, StartedFile(connection=connection_id(URL), start_id="s"))
    kodi = FakeKodi(rpc_handlers={"XBMC.GetInfoBooleans": lambda p: {"Library.IsScanningVideo": False}})
    engine, clock = EngineSpy(), Clock()
    hooks = SyncHooks(kodi=kodi, engine=engine, own=OwnWrites(), plays=RecentPlays(), files=FileIndex(),
                      gate=MarkGate(path, file_signature), buffer=PersonBuffer(), clock=clock, utc_now=lambda: "T",
                      script_files=lambda: file_signature(path), started_path=path)  # fmt: skip
    hooks.on_settings(Settings(webhook_base_url=URL, webhook_token="t"))
    snapshot = IndexSnapshot(index=PlaylistIndex(), built_at=1.0, invalidated_at=0.0, viewers=())
    hooks.tick(playing=False, snapshot=snapshot)
    return hooks, engine, clock, kodi, path, lambda playing=False: hooks.tick(playing=playing, snapshot=snapshot)


def _fail(engine, clock, since=None):
    engine.since = clock.now if since is None else since
    engine.failed_at = clock.now


def test_sync_failing_for_an_hour_is_shown_once_and_never_during_playback(tmp_path):
    _, engine, clock, kodi, _, tick = _failing_hooks(tmp_path)
    _fail(engine, clock)
    start = clock.now
    clock.now += FAILING_NOTICE_SECONDS - 1
    _fail(engine, clock, since=start)
    tick()
    assert kodi.notifications == []
    clock.now += 1
    tick(playing=True)
    _fail(engine, clock, since=start)
    tick(playing=True)
    assert kodi.notifications == []
    clock.now += PLAYBACK_QUIET_SECONDS
    tick()
    _fail(engine, clock, since=start)
    tick()
    assert kodi.notifications == [("#30264", "#30263")]
    # Once per Kodi start, though sync goes on failing.
    clock.now += 2 * FAILING_NOTICE_SECONDS
    _fail(engine, clock, since=start)
    tick()
    assert len(kodi.notifications) == 1


def test_one_failure_before_a_long_film_waits_for_a_failure_after_it(tmp_path):
    _, engine, clock, kodi, _, tick = _failing_hooks(tmp_path)
    _fail(engine, clock)
    start = clock.now
    tick(playing=True)
    clock.now += 2 * FAILING_NOTICE_SECONDS
    tick(playing=True)
    clock.now += PLAYBACK_QUIET_SECONDS
    tick()
    # Sync has not tried again since the film: an hour-old failure says nothing yet.
    assert kodi.notifications == []
    _fail(engine, clock, since=start)
    tick()
    assert kodi.notifications == [("#30264", "#30263")]


def test_a_refusal_is_shown_after_playback_though_nothing_is_tried_again(tmp_path):
    _, engine, clock, kodi, _, tick = _failing_hooks(tmp_path)
    _fail(engine, clock)
    engine.stopped = True
    tick(playing=True)
    clock.now += FAILING_NOTICE_SECONDS
    tick(playing=True)
    assert kodi.notifications == []
    clock.now += PLAYBACK_QUIET_SECONDS
    tick()
    assert kodi.notifications == [("#30264", "#30263")]


def test_sync_that_recovered_shows_nothing(tmp_path):
    _, engine, clock, kodi, _, tick = _failing_hooks(tmp_path)
    _fail(engine, clock)
    clock.now += FAILING_NOTICE_SECONDS - 10
    engine.since = None
    clock.now += FAILING_NOTICE_SECONDS
    tick()
    assert kodi.notifications == []


def test_stopped_sync_shows_no_failure_notice(tmp_path):
    _, engine, clock, kodi, path, tick = _failing_hooks(tmp_path)
    _fail(engine, clock)
    start = clock.now
    assert stop_started(path)
    clock.now += 2 * FAILING_NOTICE_SECONDS
    _fail(engine, clock, since=start)
    tick()
    assert kodi.notifications == []


def test_a_new_start_counts_the_hour_again(tmp_path):
    _, engine, clock, kodi, path, tick = _failing_hooks(tmp_path)
    _fail(engine, clock)
    start = clock.now
    clock.now += FAILING_NOTICE_SECONDS
    write_started(path, StartedFile(connection=connection_id(URL), start_id="s2"))
    restarted = clock.now
    _fail(engine, clock, since=start)
    tick()
    assert kodi.notifications == []
    clock.now = restarted + FAILING_NOTICE_SECONDS
    _fail(engine, clock, since=start)
    tick()
    assert kodi.notifications == [("#30264", "#30263")]
