"""Test doubles. Each is bound to its protocol by an annotated assignment in the tests, so
a protocol that grows a method fails type checking until the double catches up."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from resources.lib.kodi import WINDOW_INVALID


class FakeProgress:
    def __init__(self, heading: str, message: str, cancel_at: int | None) -> None:
        self.heading = heading
        self.updates: list[tuple[int, str]] = [(0, message)]
        self.closed = False
        self._cancel_at = cancel_at

    def update(self, percent: int, message: str) -> None:
        self.updates.append((percent, message))

    def canceled(self) -> bool:
        return self._cancel_at is not None and len(self.updates) > self._cancel_at

    def close(self) -> None:
        self.closed = True


class FakeKodi:
    def __init__(
        self,
        rpc_handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] | None = None,
        settings: dict[str, str] | None = None,
        files: dict[str, str] | None = None,
        who_watched_answer: tuple[str, ...] | None = None,
        confirm_window_answer: bool = False,
        input_answer: str = "",
        input_answers: list[str] | None = None,
        confirm_answer: bool = False,
        dialog_id: int = WINDOW_INVALID,
        playing: bool = True,
        playing_video: bool | None = None,
        position_ms: int | None = None,
        duration_ms: int | None = None,
        position_raises: bool = False,
        duration_raises: bool = False,
        info_labels: dict[str, str] | None = None,
        root: str = "/kodi",
    ) -> None:
        self.rpc_handlers = dict(rpc_handlers or {})
        self.settings = dict(settings or {})
        self.files = dict(files or {})
        self.who_watched_answer = who_watched_answer
        self.who_watched_calls: list[Any] = []
        self.rate_answers: list[Any] = []
        self.rate_requests: list[Any] = []
        self.user_ratings: list[tuple[str, int, int]] = []
        self.user_rating_ok = True
        self.confirm_window_answer = confirm_window_answer
        self.confirm_window_calls: list[tuple[str, str]] = []
        self.list_window_results: list[Any] = []
        self.list_window_calls: list[tuple[Any, Any]] = []
        self.remembered_window_results: list[Any] = []
        self.remembered_window_calls: list[tuple[Any, Any]] = []
        self.viewers_window_results: list[Any] = []
        self.viewers_window_calls: list[tuple[Any, str]] = []
        self.input_answer = input_answer
        # Consumed in order, for a flow that asks more than one question.
        self.input_answers = list(input_answers or [])
        self.input_calls: list[tuple[str, str]] = []
        self.confirm_answer = confirm_answer
        self.dialog_id = dialog_id
        self.playing = playing
        self.sync_setup_requests: list[Any] = []
        self.sync_setup_answer: Any = None
        # What reload_settings reads, standing in for settings.xml; None keeps the settings.
        self.saved_settings: dict[str, str] | None = None
        self.settings_reloads = 0
        self.progress_dialogs: list[FakeProgress] = []
        # The Cancel press: the progress dialog reports canceled from this update on.
        self.cancel_progress_at: int | None = None
        self.sync_status_requests: list[Any] = []
        self.sync_status_answers: list[Any] = []
        self.choices: list[tuple[str, str, str]] = []
        self.choice_answer: bool | None = None
        # None: a video whenever something plays.
        self.playing_video = playing_video
        self.position_ms = position_ms
        self.duration_ms = duration_ms
        self.position_raises = position_raises
        self.duration_raises = duration_raises
        self.info_labels = dict(info_labels or {})
        self.window_properties: dict[str, str] = {}
        self.window_property_raises = False
        self.video_info: dict[str, Any] = {}
        self.video_info_raises = False
        self.video_info_calls = 0
        self.current_file = ""
        self.root = root
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.notifications: list[tuple[str, str]] = []
        self.confirm_calls: list[tuple[str, str, int]] = []
        self.ok_calls: list[tuple[str, str]] = []
        self.writes: list[tuple[str, str]] = []
        self.logged: list[tuple[str, int]] = []

    def jsonrpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((method, dict(params or {})))
        handler = self.rpc_handlers.get(method)
        assert handler is not None, f"unstubbed JSON-RPC method: {method}"
        return handler(dict(params or {}))

    def setting(self, key: str) -> str:
        return self.settings.get(key, "")

    def reload_settings(self) -> None:
        self.settings_reloads += 1
        if self.saved_settings is not None:
            self.settings = dict(self.saved_settings)

    def setting_bool(self, key: str) -> bool:
        return self.settings.get(key, "").lower() == "true"

    def setting_int(self, key: str) -> int:
        raw = self.settings.get(key, "")
        return int(raw) if raw else 0

    def set_setting(self, key: str, value: str) -> None:
        self.writes.append((key, value))
        self.settings[key] = value
        if self.saved_settings is not None:
            # Kodi saves this object's whole copy (Addon.cpp setSetting, SaveSettings).
            self.saved_settings = dict(self.settings)

    def addon_version(self) -> str:
        return "0.1.0"

    def info_label(self, key: str) -> str:
        return self.info_labels.get(key, "")

    def window_property(self, key: str) -> str:
        if self.window_property_raises:
            raise RuntimeError("no window")
        return self.window_properties.get(key, "")

    def translate(self, path: str) -> str:
        return path.replace("special://", f"{self.root}/")

    def read_text(self, path: str, max_bytes: int = 256 * 1024) -> str | None:
        text = self.files.get(path)
        return text[:max_bytes] if text is not None else None

    def is_playing(self) -> bool:
        return self.playing

    def sync_setup_window(self, request: Any) -> Any:
        self.sync_setup_requests.append(request)
        return self.sync_setup_answer

    def progress(self, heading: str, message: str) -> FakeProgress:
        dialog = FakeProgress(heading, message, self.cancel_progress_at)
        self.progress_dialogs.append(dialog)
        return dialog

    def sync_status_window(self, request: Any) -> Any:
        self.sync_status_requests.append(request)
        return self.sync_status_answers.pop(0) if self.sync_status_answers else ""

    def choice_window(self, heading: str, message: str, yes: str, no: str) -> bool | None:
        self.choices.append((heading, yes, no))
        return self.choice_answer

    def is_playing_video(self) -> bool:
        return self.playing if self.playing_video is None else self.playing_video

    def player_times(self) -> tuple[int | None, int | None]:
        position = None if self.position_raises else self.position_ms
        duration = None if self.duration_raises else self.duration_ms
        # Same rule as KodiRuntime: Kodi reports 0.0 for an unknown duration, and the whole
        # optional-percent design rests on that becoming None rather than zero.
        return position, (duration if duration else None)

    def player_video_info(self) -> dict[str, Any]:
        self.video_info_calls += 1
        if self.video_info_raises:
            raise RuntimeError("not playing")
        return dict(self.video_info)

    def playing_file(self) -> str:
        return self.current_file if self.playing else ""

    def topmost_dialog_id(self) -> int:
        return self.dialog_id

    def who_watched(self, request: Any) -> tuple[str, ...] | None:
        self.who_watched_calls.append(request)
        return self.who_watched_answer

    def rate(self, request: Any) -> int | None:
        """Answers from rate_answers in order, None once they run out; a callable answer is run
        first, like the player callbacks a real window's doModal runs, and its return value is
        the answer."""
        self.rate_requests.append(request)
        if not self.rate_answers:
            return None
        answer: Any = self.rate_answers.pop(0)
        if callable(answer):
            answer = answer()
        return answer

    def set_user_rating(self, media_type: str, library_id: int, value: int) -> bool:
        self.user_ratings.append((media_type, library_id, value))
        return self.user_rating_ok

    def confirm_window(self, heading: str, message: str) -> bool:
        self.confirm_window_calls.append((heading, message))
        return self.confirm_window_answer

    def list_window(self, request: Any, state: Any) -> Any:
        from resources.lib.ui.list_window import ListResult

        self.list_window_calls.append((request, state))
        if self.list_window_results:
            return self.list_window_results.pop(0)
        return ListResult("close", state)

    def remembered_window(self, request: Any, state: Any) -> Any:
        from resources.lib.ui.list_window import ListResult

        self.remembered_window_calls.append((request, state))
        if self.remembered_window_results:
            return self.remembered_window_results.pop(0)
        return ListResult("close", state)

    def viewers_window(self, request: Any, key: str) -> Any:
        from resources.lib.ui.viewers_window import ViewersResult

        self.viewers_window_calls.append((request, key))
        if self.viewers_window_results:
            return self.viewers_window_results.pop(0)
        return ViewersResult("close", key)

    def text_input(self, heading: str, default: str = "") -> str:
        self.input_calls.append((heading, default))
        if self.input_answers:
            return self.input_answers.pop(0)
        return self.input_answer

    def confirm(self, heading: str, message: str, autoclose: int = 0) -> bool:
        self.confirm_calls.append((heading, message, autoclose))
        return self.confirm_answer

    def notify(self, heading: str, message: str) -> None:
        self.notifications.append((heading, message))

    def ok(self, heading: str, message: str) -> None:
        self.ok_calls.append((heading, message))

    def localised(self, string_id: int) -> str:
        return f"#{string_id}"

    def log(self, message: str, level: int) -> None:
        self.logged.append((message, level))
