from __future__ import annotations

from typing import Any

import pytest

from resources.lib.kodi import KodiRpcError, KodiRuntime
from resources.lib.ui import window as window_mod
from resources.lib.ui.list_window import ListRequest, ListResult, ListState
from resources.lib.ui.rating import RATE_FAILED, RateRequest
from resources.lib.ui.who_watched import WhoWatchedRequest


class RecordingPlayer:
    def __init__(self, time_value=None, total_value=None) -> None:
        self.time_value = time_value
        self.total_value = total_value

    def isPlaying(self) -> bool:
        return True

    def isPlayingVideo(self) -> bool:
        return True

    def getTime(self) -> float:
        if self.time_value is None:
            raise RuntimeError("not playing")
        return self.time_value

    def getTotalTime(self) -> float:
        if self.total_value is None:
            raise RuntimeError("not playing")
        return self.total_value


@pytest.fixture
def runtime():
    return KodiRuntime(player=RecordingPlayer(30.0, 120.0))


def test_player_times_converts_seconds_to_milliseconds(runtime):
    assert runtime.player_times() == (30_000, 120_000)


def test_a_window_property_is_read_from_the_home_window(runtime, monkeypatch):
    class Window:
        def __init__(self, window_id: int) -> None:
            self.window_id = window_id

        def getProperty(self, key: str) -> str:
            return f"{self.window_id}:{key}"

    monkeypatch.setattr(runtime._xbmcgui, "Window", Window, raising=False)
    assert runtime.window_property("script.trakt.ids") == "10000:script.trakt.ids"


def test_the_playing_file_is_empty_when_nothing_plays(runtime):
    runtime._player.getPlayingFile = lambda: "https://cdn/x.mkv"
    assert runtime.playing_file() == "https://cdn/x.mkv"

    def idle() -> str:
        raise RuntimeError("Kodi is not playing any file")

    runtime._player.getPlayingFile = idle
    assert runtime.playing_file() == ""


def test_the_players_own_video_info_uses_the_json_rpc_names(runtime):
    class Tag:
        def getUniqueID(self, key: str) -> str:
            return {"tmdb": "1419"}.get(key, "")

    values = {
        "getIMDBNumber": "tt1219024",
        "getMediaType": "episode",
        "getTitle": "An episode",
        "getTVShowTitle": "A show",
        "getSeason": 1,
        "getEpisode": 2,
        "getYear": 2026,
    }
    for name, value in values.items():
        setattr(Tag, name, lambda self, value=value: value)
    runtime._player.getVideoInfoTag = Tag
    assert runtime.player_video_info() == {
        "type": "episode",
        "title": "An episode",
        "showtitle": "A show",
        "season": 1,
        "episode": 2,
        "year": 2026,
        "uniqueid": {"tmdb": "1419", "unknown": "tt1219024"},
    }


def test_a_negative_position_is_clamped_to_zero():
    """Observed on a real Kodi: getTime() returned -0.028 at the instant onAVStarted fired.

    A negative position is not a state the player can be in, and it reached the wire as
    position_ms: -28, which the receiver would carry into a resume point.
    """
    assert KodiRuntime(player=RecordingPlayer(-0.028, 120.0)).player_times() == (0, 120_000)


def test_only_warnings_and_errors_reach_kodi_log_without_debug_logging(runtime, monkeypatch):
    """Kodi's add-on rules allow only the debug level for routine lines, so a normal kodi.log
    shows what needs attention and nothing else."""
    import xbmc

    sent: list[tuple[str, int]] = []
    monkeypatch.setattr(xbmc, "log", lambda message, level: sent.append((message, level)), raising=False)
    for level in (20, 30, 40):
        runtime.log(f"line{level}", level)
    assert sent == [("line20", xbmc.LOGDEBUG), ("line30", xbmc.LOGWARNING), ("line40", xbmc.LOGERROR)]


def test_a_zero_duration_is_reported_as_unknown():
    got = KodiRuntime(player=RecordingPlayer(30.0, 0.0)).player_times()
    assert got == (30_000, None)


def test_a_failed_duration_read_keeps_the_position():
    got = KodiRuntime(player=RecordingPlayer(30.0, None)).player_times()
    assert got == (30_000, None)


def test_a_failed_position_read_still_reports_the_duration():
    got = KodiRuntime(player=RecordingPlayer(None, 120.0)).player_times()
    assert got == (None, 120_000)


def test_jsonrpc_raises_on_an_error_body(runtime, monkeypatch):
    monkeypatch.setattr(runtime._xbmc, "executeJSONRPC", lambda request: '{"error": {"code": -32601}}')
    with pytest.raises(KodiRpcError):
        runtime.jsonrpc("No.Such.Method")


def test_jsonrpc_wraps_a_non_dict_result(runtime, monkeypatch):
    monkeypatch.setattr(runtime._xbmc, "executeJSONRPC", lambda request: '{"result": [1, 2]}')
    assert runtime.jsonrpc("Player.GetActivePlayers") == {"result": [1, 2]}


def test_read_text_bounds_the_read_rather_than_slicing_afterwards(runtime, monkeypatch):
    asked = {}

    class File:
        def __init__(self, path, mode="r") -> None: ...

        def read(self, count=0):
            asked["count"] = count
            return "x" * 10

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(runtime._xbmcvfs, "exists", lambda path: True)
    monkeypatch.setattr(runtime._xbmcvfs, "File", File)
    runtime.read_text("special://profile/advancedsettings.xml", max_bytes=10)
    assert asked["count"] == 10


REQUEST = WhoWatchedRequest(title="t", subtitle="", poster="", names=("anna", "bob"), autoclose_seconds=120)


def test_who_watched_opens_the_window_from_the_font_adapted_path(runtime, monkeypatch):
    opened = {}

    class Dialog(window_mod.WhoWatchedDialog):
        def __init__(self, xml, path, skin, resolution) -> None:
            super().__init__(xml, path, skin, resolution)
            opened.update(xml=xml, path=path)

        def doModal(self) -> None:
            self.finish("done", ("bob",))

    monkeypatch.setattr(window_mod, "WhoWatchedDialog", Dialog)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.who_watched(REQUEST) == ("bob",)
    assert opened == {"xml": "crosswatch-who.xml", "path": "/generated"}


def test_who_watched_failure_is_a_cancel(runtime, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("Unable to load skin file")

    monkeypatch.setattr(window_mod, "WhoWatchedDialog", broken)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.who_watched(REQUEST) is None


def test_who_watched_failure_logs_the_window_and_error_type_only(runtime, monkeypatch):
    from resources.lib import log as logmod

    captured: list[str] = []
    logmod.configure(log_dir=None, debug=False, sink=lambda message, level: captured.append(message))

    def broken(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(window_mod, "WhoWatchedDialog", broken)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    runtime.who_watched(REQUEST)
    line = next(m for m in captured if "ui.window_failed" in m)
    assert "who_watched" in line and "RuntimeError" in line and "secret detail" not in line


def test_confirm_window_returns_true_only_for_yes(runtime, monkeypatch):
    class Dialog(window_mod.ConfirmDialog):
        def doModal(self) -> None:
            self.finish("yes", True)

    monkeypatch.setattr(window_mod, "ConfirmDialog", Dialog)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.confirm_window("h", "m") is True


def test_confirm_window_back_and_failure_are_no(runtime, monkeypatch):
    class Back(window_mod.ConfirmDialog):
        def doModal(self) -> None:
            self.finish("back")

    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    monkeypatch.setattr(window_mod, "ConfirmDialog", Back)
    assert runtime.confirm_window("h", "m") is False

    def broken(*args, **kwargs):
        raise RuntimeError("no skin file")

    monkeypatch.setattr(window_mod, "ConfirmDialog", broken)
    assert runtime.confirm_window("h", "m") is False


LIST_REQUEST = ListRequest(
    heading="h", rows=(), count_one="1", count_all="%s", bulk_all="Forget all", bulk_shown="Forget %s shown"
)


def test_list_window_returns_what_the_window_returned(runtime, monkeypatch):
    class Dialog(window_mod.PickListDialog):
        def doModal(self) -> None:
            self.finish("done", ListResult("done", ListState(search="x"), keys=("k",)))

    monkeypatch.setattr(window_mod, "PickListDialog", Dialog)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.list_window(LIST_REQUEST, ListState()) == ListResult("done", ListState(search="x"), keys=("k",))


def test_list_window_back_or_failure_is_close_with_the_state_kept(runtime, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no skin file")

    monkeypatch.setattr(window_mod, "PickListDialog", broken)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    state = ListState(search="a")
    assert runtime.list_window(LIST_REQUEST, state) == ListResult("close", state)


PICK_REQUEST = ListRequest(heading="h", rows=(), count_one="1", count_all="%s")


def test_list_window_opens_the_pick_window(runtime, monkeypatch):
    opened = []

    class Pick(window_mod.PickListDialog):
        def doModal(self) -> None:
            opened.append(type(self))
            self.finish("done", ListResult("done", ListState(), keys=("a",)))

    monkeypatch.setattr(window_mod, "PickListDialog", Pick)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.list_window(PICK_REQUEST, ListState()) == ListResult("done", ListState(), keys=("a",))
    assert opened == [Pick]


def test_a_failed_pick_window_is_a_logged_close(runtime, monkeypatch):
    from resources.lib import log as logmod

    captured: list[str] = []
    logmod.configure(log_dir=None, debug=False, sink=lambda message, level: captured.append(message))

    def broken(*args, **kwargs):
        raise RuntimeError("no skin file")

    monkeypatch.setattr(window_mod, "PickListDialog", broken)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.list_window(PICK_REQUEST, ListState()) == ListResult("close", ListState())
    line = next(m for m in captured if "ui.window_failed" in m)
    assert "pick_list" in line and "RuntimeError" in line


def test_viewers_window_returns_what_the_household_did(runtime, monkeypatch):
    from resources.lib.ui.viewers_window import ViewersRequest, ViewersResult

    request = ViewersRequest(heading="Viewers", count="", rows=(), more="", route_ok="", route_missing="")

    class Dialog(window_mod.ViewersDialog):
        def doModal(self) -> None:
            self.finish("add", ViewersResult("add", ""))

    monkeypatch.setattr(window_mod, "ViewersDialog", Dialog)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.viewers_window(request, "") == ViewersResult("add", "")


def test_viewers_window_back_or_failure_closes_on_the_key(runtime, monkeypatch):
    from resources.lib.ui.viewers_window import ViewersRequest, ViewersResult

    request = ViewersRequest(heading="Viewers", count="", rows=(), more="", route_ok="", route_missing="")

    def broken(*args, **kwargs):
        raise RuntimeError("no skin file")

    monkeypatch.setattr(window_mod, "ViewersDialog", broken)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.viewers_window(request, "anna") == ViewersResult("close", "anna")


def test_remembered_window_returns_what_the_household_did(runtime, monkeypatch):
    request = ListRequest(heading="h", rows=(), count_one="1", count_all="%s")

    class Dialog(window_mod.RememberedDialog):
        def doModal(self) -> None:
            self.finish("forget", ListResult("forget", ListState(key="a"), key="a"))

    monkeypatch.setattr(window_mod, "RememberedDialog", Dialog)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.remembered_window(request, ListState()) == ListResult("forget", ListState(key="a"), key="a")


def test_remembered_window_back_or_failure_closes_keeping_the_state(runtime, monkeypatch):
    request = ListRequest(heading="h", rows=(), count_one="1", count_all="%s")

    def broken(*args, **kwargs):
        raise RuntimeError("no skin file")

    monkeypatch.setattr(window_mod, "RememberedDialog", broken)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    state = ListState(search="x", key="a")
    assert runtime.remembered_window(request, state) == ListResult("close", state)


RATE_REQUEST = RateRequest(title="t", subtitle="", poster="", question="How was it?", autoclose_seconds=60)


def _rating_window(monkeypatch, behaviour):
    class Dialog(window_mod.RatingDialog):
        def doModal(self) -> None:
            behaviour(self)

    monkeypatch.setattr(window_mod, "RatingDialog", Dialog)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")


def test_rate_returns_the_score_given(runtime, monkeypatch):
    _rating_window(monkeypatch, lambda dialog: dialog.finish("score", 8))
    assert runtime.rate(RATE_REQUEST) == 8


def test_rate_returns_zero_for_remove_and_none_for_skip(runtime, monkeypatch):
    _rating_window(monkeypatch, lambda dialog: dialog.finish("remove", 0))
    assert runtime.rate(RATE_REQUEST) == 0
    _rating_window(monkeypatch, lambda dialog: dialog.finish("skip"))
    assert runtime.rate(RATE_REQUEST) is None


def test_a_rating_window_that_cannot_be_built_is_a_failure_not_a_skip(runtime, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("Unable to load skin file")

    monkeypatch.setattr(window_mod, "RatingDialog", broken)
    monkeypatch.setattr("resources.lib.ui.skin_fonts.ensure_generated", lambda addon_id: "/generated")
    assert runtime.rate(RATE_REQUEST) == RATE_FAILED


def test_a_rating_window_whose_fill_failed_is_a_failure(runtime, monkeypatch):
    _rating_window(monkeypatch, lambda dialog: dialog.finish("error"))
    assert runtime.rate(RATE_REQUEST) == RATE_FAILED


@pytest.mark.parametrize(
    ("media_type", "method", "key"),
    [("movie", "VideoLibrary.SetMovieDetails", "movieid"), ("episode", "VideoLibrary.SetEpisodeDetails", "episodeid")],
)
def test_set_user_rating_writes_the_library(runtime, monkeypatch, media_type, method, key):
    calls = []
    monkeypatch.setattr(runtime, "jsonrpc", lambda m, p=None: calls.append((m, p)) or {"result": "OK"})
    assert runtime.set_user_rating(media_type, 12, 8) is True
    assert calls == [(method, {key: 12, "userrating": 8})]


def test_a_failed_library_write_is_reported_not_raised(runtime, monkeypatch):
    def fail(method, params=None):
        raise KodiRpcError(method, {"code": -32602})

    monkeypatch.setattr(runtime, "jsonrpc", fail)
    assert runtime.set_user_rating("movie", 12, 8) is False


def test_progress_drives_kodis_progress_dialog(runtime, monkeypatch):
    calls: list[tuple[Any, ...]] = []

    class DialogProgress:
        def create(self, heading: str, message: str) -> None:
            calls.append(("create", heading, message))

        def update(self, percent: int, message: str) -> None:
            calls.append(("update", percent, message))

        def iscanceled(self) -> bool:
            return True

        def close(self) -> None:
            calls.append(("close",))

    monkeypatch.setattr(runtime._xbmcgui, "DialogProgress", DialogProgress, raising=False)
    progress = runtime.progress("Library sync", "Reading the library")
    progress.update(140, "Reading films")
    assert progress.canceled()
    progress.close()
    assert calls == [("create", "Library sync", "Reading the library"), ("update", 100, "Reading films"), ("close",)]


def test_reload_settings_reads_through_a_new_addon_object(runtime, monkeypatch):
    made: list[object] = []

    class Addon:
        def __init__(self) -> None:
            made.append(self)

        def getSetting(self, key: str) -> str:
            return "from disk"

    monkeypatch.setattr(runtime._xbmcaddon, "Addon", Addon)
    runtime.reload_settings()
    assert len(made) == 1 and runtime.setting("connection_status") == "from disk"
