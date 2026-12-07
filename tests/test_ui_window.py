from __future__ import annotations

import time
from typing import Any

import pytest

from resources.lib.constants import (
    PROMPT_EVERYONE,
    WHO_WATCHED_DONE,
    WHO_WATCHED_QUESTION,
    WINDOW_CANCEL,
    WINDOW_CLOSE,
    WINDOW_CLOSES_IN,
    WINDOW_COUNT_SOME,
    WINDOW_NO,
    WINDOW_SEARCH,
    WINDOW_VIEWER,
    WINDOW_YES,
)
from resources.lib.ui.list_window import ListFilter, ListRequest, ListRow, ListState
from resources.lib.ui.panel import PanelLine
from resources.lib.ui.rating import RateRequest
from resources.lib.ui.sync_setup import SetupRequest, SetupResult
from resources.lib.ui.sync_status import SEND_RATINGS, StatusRequest, StatusRow
from resources.lib.ui.viewers_window import ViewerRow, ViewersRequest, ViewersResult
from resources.lib.ui.who_watched import WhoWatchedRequest
from resources.lib.ui.window import (
    BUTTON_ADD,
    BUTTON_BULK,
    BUTTON_CHANGE,
    BUTTON_CLOSE,
    BUTTON_DONE,
    BUTTON_FORGET_ONE,
    BUTTON_NO,
    BUTTON_PICK_DONE,
    BUTTON_PICK_EXTRA,
    BUTTON_PLAYLISTS,
    BUTTON_PROFILES,
    BUTTON_REMOVE,
    BUTTON_REMOVE_RATING,
    BUTTON_RENAME,
    BUTTON_SEND_RATINGS,
    BUTTON_SETUP_CANCEL,
    BUTTON_SETUP_CLOSE,
    BUTTON_SKIP,
    BUTTON_START,
    BUTTON_STATUS_CLOSE,
    BUTTON_VIEWERS_CLOSE,
    BUTTON_YES,
    LIST_FILTER,
    LIST_ROWS,
    LIST_SCORES,
    LIST_SEARCH,
    LIST_VIEWERS,
    STATUS_ROWS,
    SYNC_SETUP_XML,
    SYNC_STATUS_XML,
    TOGGLE_RATINGS,
    VIEWERS_ROWS,
    ConfirmDialog,
    ListDialog,
    PickListDialog,
    RatingDialog,
    RememberedDialog,
    SyncSetupDialog,
    SyncStatusDialog,
    ViewersDialog,
    WhoWatchedDialog,
)

TEXTS = {PROMPT_EVERYONE: "Everyone", WHO_WATCHED_QUESTION: "Who watched it?", WINDOW_CLOSES_IN: "Closes in %s s"}


class FakeList:
    def __init__(self) -> None:
        self.items: list = []
        self.position = 0

    def addItem(self, item) -> None:
        self.items.append(item)

    def getListItem(self, index: int):
        return self.items[index]

    def getSelectedPosition(self) -> int:
        return self.position

    def selectItem(self, index: int) -> None:
        self.position = index


class Action:
    def __init__(self, action_id: int) -> None:
        self.action_id = action_id

    def getId(self) -> int:
        return self.action_id


def _dialog(
    names=("anna", "bob"), preselect=(), autoclose=0, on_playback=False, playing=False, aborts=()
) -> tuple[Any, FakeList]:
    """The dialog is returned as Any: it is built on the stub window (tests/stubs.py), whose
    recording helpers the Kodistubs type the checker reads does not have.

    aborts scripts wait_for_abort's answers; once used up it sleeps briefly and says no,
    so a started watch thread ticks fast without spinning."""
    request = WhoWatchedRequest(
        title="Example",
        subtitle="Season 2, episode 5",
        poster="image://p/",
        names=names,
        preselect=preselect,
        autoclose_seconds=autoclose,
        close_on_playback=on_playback,
    )
    abort_answers = list(aborts)

    def wait_for_abort(seconds: float) -> bool:
        if abort_answers:
            return abort_answers.pop(0)
        time.sleep(0.01)
        return False

    dialog: Any = WhoWatchedDialog("crosswatch-who.xml", "/addon", "Default", "1080i")
    dialog.prepare(
        request,
        localised=lambda string_id: TEXTS.get(string_id, ""),
        is_playing=lambda: playing,
        wait_for_abort=wait_for_abort,
    )
    rows = FakeList()
    dialog.set_control(LIST_VIEWERS, rows)
    return dialog, rows


def _chosen(rows) -> list[str]:
    return [item.getProperty("chosen") for item in rows.items]


def test_init_sets_the_header_and_question():
    dialog, _ = _dialog()
    dialog.onInit()
    assert dialog.getProperty("CW.Title") == "Example"
    assert dialog.getProperty("CW.Subtitle") == "Season 2, episode 5"
    assert dialog.getProperty("CW.Poster") == "image://p/"
    assert dialog.getProperty("CW.Question") == "Who watched it?"


def test_init_lists_everyone_then_the_viewers_and_focuses_the_list():
    dialog, rows = _dialog()
    dialog.onInit()
    assert [item.getLabel() for item in rows.items] == ["Everyone", "anna", "bob"]
    assert dialog.focused == LIST_VIEWERS


def test_init_ticks_the_preselected_viewers():
    dialog, rows = _dialog(preselect=("bob",))
    dialog.onInit()
    assert _chosen(rows) == ["", "", "true"]


def test_a_second_init_does_not_add_the_rows_again():
    dialog, rows = _dialog()
    dialog.onInit()
    dialog.onInit()
    assert len(rows.items) == 3


def test_clicking_a_row_toggles_it_and_everyone_follows():
    dialog, rows = _dialog()
    dialog.onInit()
    rows.position = 1
    dialog.onClick(LIST_VIEWERS)
    rows.position = 2
    dialog.onClick(LIST_VIEWERS)
    assert _chosen(rows) == ["true", "true", "true"]
    rows.position = 0
    dialog.onClick(LIST_VIEWERS)
    assert _chosen(rows) == ["", "", ""]


def test_done_returns_the_ticked_names_in_configuration_order():
    dialog, rows = _dialog(names=("anna", "bob", "carol"), preselect=("carol", "anna"))
    dialog.onInit()
    dialog.onClick(BUTTON_DONE)
    assert dialog.result == ("anna", "carol")
    assert dialog.close_reason == "done"
    assert dialog.closed == 1


def test_done_with_nobody_ticked_returns_an_empty_answer():
    dialog, _ = _dialog()
    dialog.onInit()
    dialog.onClick(BUTTON_DONE)
    assert dialog.result == ()


def test_skip_is_a_cancel():
    dialog, _ = _dialog(preselect=("anna",))
    dialog.onInit()
    dialog.onClick(BUTTON_SKIP)
    assert dialog.result is None
    assert dialog.close_reason == "skip"


def test_back_is_a_cancel():
    for action_id in (10, 92):
        dialog, _ = _dialog(preselect=("anna",))
        dialog.onInit()
        dialog.onAction(Action(action_id))
        assert dialog.result is None and dialog.close_reason == "back"


def test_other_actions_do_not_close():
    dialog, _ = _dialog()
    dialog.onInit()
    dialog.onAction(Action(7))  # select
    assert dialog.closed == 0


def test_finish_is_first_wins():
    """Done and the countdown can land in the same second; only the first one counts."""
    dialog, _ = _dialog(preselect=("anna",))
    dialog.onInit()
    assert dialog.finish("timeout") is True
    dialog.onClick(BUTTON_DONE)
    assert dialog.result is None
    assert dialog.close_reason == "timeout"
    assert dialog.closed == 1


def test_the_countdown_shows_then_closes_as_a_cancel():
    # _show_countdown and _step are driven directly: onInit would start the watch thread.
    dialog, _ = _dialog(autoclose=3)
    dialog._show_countdown()
    assert dialog.getProperty("CW.Footer") == "Closes in 3 s"
    assert dialog._step() == ""
    assert dialog.getProperty("CW.Footer") == "Closes in 2 s"
    assert dialog._step() == ""
    assert dialog._step() == "timeout"


def test_no_countdown_means_no_footer():
    dialog, _ = _dialog(autoclose=0)
    dialog.onInit()
    assert dialog.getProperty("CW.Footer") == ""


def test_playback_starting_closes_the_window():
    dialog, _ = _dialog(on_playback=True, playing=True)
    assert dialog._step() == "playback"


def test_playback_is_ignored_when_not_asked_for():
    dialog, _ = _dialog(on_playback=False, playing=True)
    assert dialog._step() == ""


def test_kodi_shutting_down_closes_the_window():
    dialog, _ = _dialog(aborts=[True])
    assert dialog._step() == "shutdown"


def test_the_watch_thread_closes_on_timeout_and_stop_joins_it():
    dialog, _ = _dialog(autoclose=1)
    dialog.onInit()
    assert dialog._thread is not None
    dialog._thread.join(timeout=2)
    assert dialog.close_reason == "timeout" and dialog.result is None
    dialog.stop()
    assert not dialog._thread.is_alive()


def test_no_thread_without_countdown_or_playback_watch():
    dialog, _ = _dialog()
    dialog.onInit()
    assert dialog._thread is None


def test_stop_after_an_outside_close_logs_and_ends_the_watch():
    dialog, _ = _dialog(on_playback=True)
    dialog.onInit()
    dialog.stop()
    assert dialog.close_reason == "closed" and dialog.result is None
    assert dialog._thread is not None and not dialog._thread.is_alive()


def test_a_window_that_fails_to_fill_closes_as_a_logged_cancel():
    """Kodi logs an exception raised in onInit and keeps the window open, so without this
    the service thread would wait on a window nobody may be there to close."""
    from resources.lib import log as logmod

    captured: list[str] = []
    logmod.configure(log_dir=None, debug=False, sink=lambda message, level: captured.append(message))
    dialog, _ = _dialog(autoclose=3)
    dialog.set_control(LIST_VIEWERS, None)  # addItem on None raises
    dialog.onInit()
    assert dialog.close_reason == "error" and dialog.result is None and dialog.closed == 1
    assert any("ui.window_failed" in line and "AttributeError" in line for line in captured)
    assert dialog._thread is None


def _confirm() -> Any:
    dialog: Any = ConfirmDialog("crosswatch-confirm.xml", "/addon", "Default", "1080i")
    dialog.prepare(
        "Remembered answers", "Forget who watched 3 shows?", lambda i: {WINDOW_YES: "Yes", WINDOW_NO: "No"}.get(i, "")
    )
    return dialog


def test_confirm_shows_its_heading_and_message_and_starts_on_no():
    dialog = _confirm()
    dialog.onInit()
    assert dialog.getProperty("CW.Heading") == "Remembered answers"
    assert dialog.getProperty("CW.Message") == "Forget who watched 3 shows?"
    assert dialog.focused == BUTTON_NO


def test_confirm_buttons_say_yes_and_no_unless_named():
    dialog = _confirm()
    assert (dialog.getProperty("CW.YesLabel"), dialog.getProperty("CW.NoLabel")) == ("Yes", "No")
    named: Any = ConfirmDialog("crosswatch-confirm.xml", "/addon", "Default", "1080i")
    named.prepare("142 ratings changed at once", "Send them?", lambda i: "", "Send", "Don't send")
    assert (named.getProperty("CW.YesLabel"), named.getProperty("CW.NoLabel")) == ("Send", "Don't send")


def test_confirm_yes_is_true_and_no_or_back_is_not():
    yes = _confirm()
    yes.onInit()
    yes.onClick(BUTTON_YES)
    assert yes.result is True and yes.close_reason == "yes"
    no = _confirm()
    no.onInit()
    no.onClick(BUTTON_NO)
    assert no.result is False
    back = _confirm()
    back.onInit()
    back.onAction(Action(92))
    assert back.result is None
    assert back._thread is None  # no countdown, no playback watch


LIST_TEXTS = {
    WINDOW_COUNT_SOME: "%s of %s",
    WINDOW_VIEWER: "Viewer: %s",
    WINDOW_SEARCH: "Search",
    WINDOW_CLOSE: "Close",
}
SHOWS = tuple(
    ListRow(key=k, title=t, detail=", ".join(n) or "will ask again", thumb=f"image://{k}/", names=n)
    for k, t, n in [
        ("a", "Alpha", ("anna",)),
        ("b", "Beta", ("bob",)),
        ("c", "Gamma", ("anna", "bob")),
        ("d", "Delta", ()),
    ]
)
FILTERS = (
    ListFilter("All", lambda row: True),
    ListFilter("anna", lambda row: "anna" in row.names),
    ListFilter("bob", lambda row: "bob" in row.names),
)


class FakeRows(FakeList):
    def reset(self) -> None:
        self.items = []
        self.position = 0

    def size(self) -> int:
        return len(self.items)

    def selectItem(self, index: int) -> None:
        self.position = index


class FakeEdit:
    def __init__(self) -> None:
        self.text = ""
        self.input_type: tuple[int, str] | None = None

    def getText(self) -> str:
        return self.text

    def setText(self, text: str) -> None:
        self.text = text

    def setType(self, input_type: int, heading: str) -> None:
        self.input_type = (input_type, heading)


START = ListState()


def _list(state=START, filters=FILTERS) -> tuple[Any, FakeRows, FakeEdit]:
    request = ListRequest(
        heading="Remembered answers",
        rows=SHOWS,
        count_one="1 show",
        count_all="%s shows",
        filters=filters,
        bulk_all="Forget all",
        bulk_shown="Forget %s shown",
    )
    dialog: Any = ListDialog("crosswatch-list.xml", "/addon", "Default", "1080i")
    dialog.prepare(request, state, lambda i: LIST_TEXTS.get(i, ""))
    rows, edit = FakeRows(), FakeEdit()
    dialog.set_control(LIST_ROWS, rows)
    dialog.set_control(LIST_SEARCH, edit)
    return dialog, rows, edit


def _titles(rows: FakeRows) -> list[str]:
    return [item.getLabel() for item in rows.items]


def test_the_list_opens_with_every_row_and_focus_on_the_list():
    dialog, rows, _ = _list()
    dialog.onInit()
    assert _titles(rows) == ["Alpha", "Beta", "Gamma", "Delta"]
    assert rows.items[0].getProperty("detail") == "anna" and rows.items[0].getArt("thumb") == "image://a/"
    assert dialog.getProperty("CW.Count") == "4 shows"
    assert dialog.getProperty("CW.Bulk") == "Forget all"
    assert dialog.getProperty("CW.Filter") == "Viewer: All"
    assert dialog.focused == LIST_ROWS


def test_typing_in_the_search_refilters_after_each_key():
    dialog, rows, edit = _list()
    dialog.onInit()
    dialog.setFocusId(LIST_SEARCH)
    edit.text = "a"
    dialog.onAction(Action(0))
    assert _titles(rows) == ["Alpha", "Beta", "Gamma", "Delta"]  # every title or name has an "a"
    edit.text = "alp"
    dialog.onAction(Action(0))
    assert _titles(rows) == ["Alpha"]
    assert dialog.getProperty("CW.Count") == "1 of 4"


def test_search_and_filter_combine_and_the_bulk_label_follows():
    dialog, rows, edit = _list()
    dialog.onInit()
    dialog.onClick(LIST_FILTER)  # All -> anna
    assert _titles(rows) == ["Alpha", "Gamma"]
    assert dialog.getProperty("CW.Filter") == "Viewer: anna"
    assert dialog.getProperty("CW.Bulk") == "Forget 2 shown"
    dialog.setFocusId(LIST_SEARCH)
    edit.text = "gam"
    dialog.onAction(Action(0))
    assert _titles(rows) == ["Gamma"]
    dialog.onClick(LIST_FILTER)  # anna -> bob, search kept
    assert _titles(rows) == ["Gamma"]
    dialog.onClick(LIST_FILTER)  # bob -> All
    assert dialog.getProperty("CW.Filter") == "Viewer: All"


def test_nothing_matching_shows_the_empty_line():
    dialog, rows, edit = _list()
    dialog.onInit()
    dialog.setFocusId(LIST_SEARCH)
    edit.text = "zzz"
    dialog.onAction(Action(0))
    assert rows.items == []
    assert dialog.getProperty("CW.Empty") == "true"
    assert dialog.getProperty("CW.Count") == "0 of 4"


def test_the_state_carries_the_filter_and_the_selected_key():
    dialog, rows, _ = _list()
    dialog.onInit()
    dialog.onClick(LIST_FILTER)  # anna: Alpha, Gamma
    rows.position = 1
    assert dialog.state() == ListState(search="", filter_index=1, position=1, key="c")


def test_the_bulk_button_returns_the_keys_shown():
    dialog, _, _ = _list()
    dialog.onInit()
    dialog.onClick(LIST_FILTER)
    dialog.onClick(BUTTON_BULK)
    assert dialog.result.action == "bulk" and dialog.result.keys == ("a", "c")


def test_close_returns_close_and_back_is_a_cancel():
    dialog, _, _ = _list()
    dialog.onInit()
    dialog.onClick(BUTTON_CLOSE)
    assert dialog.result.action == "close"
    back, _, _ = _list()
    back.onInit()
    back.onAction(Action(10))
    assert back.result is None and back.close_reason == "back"


def test_a_kept_state_reopens_where_the_household_was():
    dialog, rows, edit = _list(ListState(search="a", filter_index=2, position=1))
    dialog.onInit()
    assert edit.text == "a"
    assert _titles(rows) == ["Beta", "Gamma"]
    assert rows.position == 1


def test_a_kept_position_past_the_end_selects_the_last_row():
    dialog, rows, _ = _list(ListState(position=9))
    dialog.onInit()
    assert rows.position == 3


def test_a_filter_index_out_of_range_falls_back_to_all():
    dialog, rows, _ = _list(ListState(filter_index=7))
    dialog.onInit()
    assert dialog.getProperty("CW.Filter") == "Viewer: All"


def test_without_filters_the_viewer_button_is_hidden():
    dialog, rows, _ = _list(filters=())
    dialog.onInit()
    assert dialog.getProperty("CW.Filter") == ""
    dialog.onClick(LIST_FILTER)
    assert _titles(rows) == ["Alpha", "Beta", "Gamma", "Delta"]


def test_a_list_that_opens_empty_focuses_the_search_so_the_household_is_not_stuck():
    """An empty list cannot take focus, and no direction leads out of nothing. The search box
    has no visibility condition, so it can take focus in the same call that fills the
    window; the viewer button only becomes visible on Kodi's next frame."""
    dialog, _, _ = _list(ListState(search="zzz"))
    dialog.onInit()
    assert dialog.focused == LIST_SEARCH


def test_the_bulk_button_does_nothing_when_nothing_is_shown():
    """It would read 'Forget 0 shown', close and reopen for nothing."""
    dialog, rows, edit = _list()
    dialog.onInit()
    dialog.setFocusId(LIST_SEARCH)
    edit.text = "zzz"
    dialog.onAction(Action(0))
    dialog.onClick(BUTTON_BULK)
    assert dialog.closed == 0 and dialog.result is None


def test_nothing_shown_empties_the_bulk_label_so_the_button_hides():
    dialog, _, edit = _list()
    dialog.onInit()
    dialog.setFocusId(LIST_SEARCH)
    edit.text = "zzz"
    dialog.onAction(Action(0))
    assert dialog.getProperty("CW.Bulk") == ""


def test_the_search_keyboard_is_headed_search_not_kodis_enter_value():
    dialog, _, edit = _list()
    dialog.onInit()
    assert edit.input_type == (0, "Search")  # xbmcgui.INPUT_TYPE_TEXT


def test_the_close_button_reads_close_on_a_plain_list():
    dialog, _, _ = _list()
    dialog.onInit()
    assert dialog.getProperty("CW.Close") == "Close"


PICK_TEXTS = {**LIST_TEXTS, WINDOW_CANCEL: "Cancel"}
PLAYLISTS = tuple(
    ListRow(key=name, title=name, detail=detail, tag=tag)
    for name, detail, tag in [
        ("Anna TV", "", ""),
        ("Cartoons", "Also bob", ""),
        ("Films", "", ""),
        ("Eps", "", "not a TV show or film playlist"),
    ]
)


def _pick(ticked=("Cartoons", "Eps"), state=START, extra="") -> tuple[Any, FakeRows, FakeEdit]:
    request = ListRequest(
        heading="Playlists for anna",
        rows=PLAYLISTS,
        count_one="1 playlist",
        count_all="%s playlists",
        ticked=ticked,
        extra=extra,
    )
    dialog: Any = PickListDialog("crosswatch-list.xml", "/addon", "Default", "1080i")
    dialog.prepare(request, state, lambda i: PICK_TEXTS.get(i, ""))
    rows, edit = FakeRows(), FakeEdit()
    dialog.set_control(LIST_ROWS, rows)
    dialog.set_control(LIST_SEARCH, edit)
    return dialog, rows, edit


def test_a_pick_list_opens_with_its_ticks_and_says_cancel():
    dialog, rows, _ = _pick()
    dialog.onInit()
    assert _chosen(rows) == ["", "true", "", "true"]
    assert dialog.getProperty("CW.Close") == "Cancel"
    assert dialog.getProperty("CW.Bulk") == ""
    assert dialog.getProperty("CW.Filter") == ""
    assert dialog.getProperty("CW.Count") == "4 playlists"
    assert dialog.focused == LIST_ROWS


def test_ok_on_a_row_ticks_it_in_place_without_closing():
    dialog, rows, _ = _pick()
    dialog.onInit()
    rows.position = 2
    first = rows.items[0]
    dialog.onClick(LIST_ROWS)
    assert _chosen(rows) == ["", "true", "true", "true"]
    assert rows.items[0] is first and rows.position == 2  # not refilled, not moved
    assert dialog.closed == 0
    dialog.onClick(LIST_ROWS)
    assert _chosen(rows) == ["", "true", "", "true"]


def test_ticks_survive_a_search():
    dialog, rows, edit = _pick()
    dialog.onInit()
    dialog.setFocusId(LIST_SEARCH)
    edit.text = "a"  # Anna TV, Cartoons
    dialog.onAction(Action(0))
    assert _titles(rows) == ["Anna TV", "Cartoons"]
    assert _chosen(rows) == ["", "true"]


def test_done_returns_ticked_rows_the_search_hides():
    dialog, rows, edit = _pick()
    dialog.onInit()
    dialog.setFocusId(LIST_SEARCH)
    edit.text = "anna"
    dialog.onAction(Action(0))
    rows.position = 0
    dialog.onClick(LIST_ROWS)  # tick Anna TV
    dialog.onClick(BUTTON_PICK_DONE)
    assert dialog.result.action == "done"
    assert dialog.result.keys == ("Anna TV", "Cartoons", "Eps")  # row order, hidden ones kept
    assert dialog.close_reason == "done"


def test_done_with_nothing_ticked_returns_no_keys():
    dialog, _, _ = _pick(ticked=())
    dialog.onInit()
    dialog.onClick(BUTTON_PICK_DONE)
    assert dialog.result.action == "done" and dialog.result.keys == ()


def test_the_extra_button_returns_what_is_ticked():
    dialog, _, _ = _pick(extra="Type a name")
    dialog.onInit()
    assert dialog.getProperty("CW.Extra") == "Type a name"
    dialog.onClick(BUTTON_PICK_EXTRA)
    assert dialog.result.action == "extra"
    assert dialog.result.keys == ("Cartoons", "Eps")
    assert dialog.close_reason == "extra"


def test_without_a_label_the_extra_button_does_nothing():
    dialog, _, _ = _pick()
    dialog.onInit()
    assert dialog.getProperty("CW.Extra") == ""
    dialog.onClick(BUTTON_PICK_EXTRA)
    assert dialog.result is None


def test_cancel_and_back_return_no_choice():
    dialog, _, _ = _pick()
    dialog.onInit()
    dialog.onClick(BUTTON_CLOSE)
    assert dialog.result.action == "close" and dialog.result.keys == ()
    back, _, _ = _pick()
    back.onInit()
    back.onAction(Action(92))
    assert back.result is None and back.close_reason == "back"


def test_the_bulk_button_does_nothing_on_a_pick_list():
    dialog, _, _ = _pick()
    dialog.onInit()
    dialog.onClick(BUTTON_BULK)
    assert dialog.closed == 0


VIEWER_ROWS = (
    ViewerRow("anna", (PanelLine("Playlists", heading=True), PanelLine("Anna TV"))),
    ViewerRow("bob", (PanelLine("Gone", tag="missing", warn=True),)),
)


def _viewers(rows=VIEWER_ROWS, key="") -> tuple[Any, FakeRows]:
    request = ViewersRequest(
        heading="Viewers",
        count="2 viewers",
        rows=rows,
        more="and %s more",
        route_ok="CrossWatch route",
        route_missing="No CrossWatch route",
    )
    dialog: Any = ViewersDialog("crosswatch-viewers.xml", "/addon", "Default", "1080i")
    dialog.prepare(request, key, lambda i: "")
    rows_control = FakeRows()
    dialog.set_control(VIEWERS_ROWS, rows_control)
    return dialog, rows_control


def test_the_viewers_window_lists_every_viewer_with_its_panel():
    dialog, rows = _viewers()
    dialog.onInit()
    assert [item.getLabel() for item in rows.items] == ["anna", "bob"]
    assert rows.items[0].getProperty("slot1_head") == "Playlists"
    assert rows.items[0].getProperty("slot2") == "Anna TV"
    assert rows.items[1].getProperty("warn") == "true"
    assert dialog.getProperty("CW.Heading") == "Viewers" and dialog.getProperty("CW.Count") == "2 viewers"
    assert dialog.getProperty("CW.Empty") == ""
    assert dialog.focused == VIEWERS_ROWS and rows.position == 0


def test_the_viewers_window_reopens_on_the_given_viewer():
    dialog, rows = _viewers(key="bob")
    dialog.onInit()
    assert rows.position == 1


def test_ok_on_a_viewer_moves_to_the_actions():
    dialog, _ = _viewers()
    dialog.onInit()
    dialog.onClick(VIEWERS_ROWS)
    assert dialog.focused == BUTTON_PLAYLISTS and dialog.closed == 0


def test_each_action_returns_the_highlighted_viewer():
    for button, action in [
        (BUTTON_PLAYLISTS, "playlists"),
        (BUTTON_PROFILES, "profiles"),
        (BUTTON_RENAME, "rename"),
        (BUTTON_REMOVE, "remove"),
        (BUTTON_ADD, "add"),
        (BUTTON_VIEWERS_CLOSE, "close"),
    ]:
        dialog, rows = _viewers()
        dialog.onInit()
        rows.position = 1
        dialog.onClick(button)
        assert dialog.result == ViewersResult(action, "bob") and dialog.close_reason == action


def test_back_closes_the_viewers_window_with_no_result():
    dialog, _ = _viewers()
    dialog.onInit()
    dialog.onAction(Action(92))
    assert dialog.result is None and dialog.close_reason == "back"


def test_an_empty_viewers_window_starts_on_add_viewer_and_offers_no_actions():
    dialog, rows = _viewers(rows=())
    dialog.onInit()
    assert rows.items == [] and dialog.getProperty("CW.Empty") == "true"
    assert dialog.focused == BUTTON_ADD
    dialog.onClick(BUTTON_REMOVE)  # hidden, but a stray click must act on nobody
    assert dialog.closed == 0
    dialog.onClick(BUTTON_ADD)
    assert dialog.result == ViewersResult("add", "")


def test_a_rows_properties_reach_its_list_item():
    rows = (ListRow(key="a", title="Alpha", properties=(("slot1", "Answer"), ("warn", "true"))),)
    request = ListRequest(heading="h", rows=rows, count_one="1", count_all="%s")
    dialog: Any = ListDialog("crosswatch-list.xml", "/addon", "Default", "1080i")
    dialog.prepare(request, START, lambda i: LIST_TEXTS.get(i, ""))
    control, edit = FakeRows(), FakeEdit()
    dialog.set_control(LIST_ROWS, control)
    dialog.set_control(LIST_SEARCH, edit)
    dialog.onInit()
    assert control.items[0].getProperty("slot1") == "Answer" and control.items[0].getProperty("warn") == "true"


def test_the_list_reopens_on_the_key_and_reports_the_selected_one():
    dialog, rows, _ = _list(ListState(position=0, key="c"))
    dialog.onInit()
    assert rows.position == 2
    rows.position = 1
    assert dialog.state().key == "b"


SPLIT_ROWS = (
    ListRow(key="a", title="Alpha", names=("anna",), properties=(("changeable", "true"),)),
    ListRow(key="b", title="Beta", names=("bob",), properties=(("changeable", ""), ("warn", "true"))),
)


def _remembered(state=START) -> tuple[Any, FakeRows]:
    request = ListRequest(
        heading="Remembered answers",
        rows=SPLIT_ROWS,
        count_one="1 show",
        count_all="%s shows",
        filters=FILTERS,
        bulk_all="Forget all",
        bulk_shown="Forget %s shown",
    )
    dialog: Any = RememberedDialog("crosswatch-remembered.xml", "/addon", "Default", "1080i")
    dialog.prepare(request, state, lambda i: LIST_TEXTS.get(i, ""))
    rows = FakeRows()
    dialog.set_control(LIST_ROWS, rows)
    dialog.set_control(LIST_SEARCH, FakeEdit())
    return dialog, rows


def test_ok_on_a_changeable_show_moves_to_change_and_on_another_to_forget():
    dialog, rows = _remembered()
    dialog.onInit()
    dialog.onClick(LIST_ROWS)
    assert dialog.focused == BUTTON_CHANGE and dialog.closed == 0
    rows.position = 1
    dialog.onClick(LIST_ROWS)
    assert dialog.focused == BUTTON_FORGET_ONE and dialog.closed == 0


def test_change_returns_the_show_with_the_state():
    dialog, rows = _remembered(ListState(key="a"))
    dialog.onInit()
    dialog.onClick(BUTTON_CHANGE)
    assert dialog.result.action == "change" and dialog.result.key == "a" and dialog.result.state.key == "a"


def test_change_on_a_show_that_cannot_change_does_nothing():
    dialog, rows = _remembered(ListState(key="b"))
    dialog.onInit()
    assert rows.position == 1
    dialog.onClick(BUTTON_CHANGE)  # hidden in the XML; a stray click must not change it
    assert dialog.closed == 0


def test_forget_returns_the_show_for_any_row():
    dialog, rows = _remembered(ListState(key="b"))
    dialog.onInit()
    dialog.onClick(BUTTON_FORGET_ONE)
    assert dialog.result.action == "forget" and dialog.result.key == "b"


def test_bulk_close_and_back_still_work_in_the_split_window():
    dialog, _ = _remembered()
    dialog.onInit()
    dialog.onClick(BUTTON_BULK)
    assert dialog.result.action == "bulk" and dialog.result.keys == ("a", "b")
    dialog, _ = _remembered()
    dialog.onInit()
    dialog.onAction(Action(92))
    assert dialog.result is None and dialog.close_reason == "back"


def test_nothing_shown_gives_forget_nothing_to_act_on():
    dialog, rows = _remembered(ListState(search="zzz"))
    dialog.onInit()
    assert rows.items == [] and dialog.getProperty("CW.Empty") == "true"
    dialog.onClick(BUTTON_FORGET_ONE)
    dialog.onClick(LIST_ROWS)
    assert dialog.closed == 0


def _rating(counter="", autoclose=0, start_score=0) -> tuple[Any, FakeList]:
    request = RateRequest(
        title="Example",
        subtitle="Season 2, episode 5",
        poster="image://p/",
        question="Anna, how was it?",
        counter=counter,
        autoclose_seconds=autoclose,
        close_on_playback=False,
        start_score=start_score,
    )
    dialog: Any = RatingDialog("crosswatch-rate.xml", "/addon", "Default", "1080i")
    dialog.prepare(
        request, localised=lambda string_id: f"w{string_id}", is_playing=lambda: False, wait_for_abort=lambda _: False
    )
    scores = FakeList()
    dialog.set_control(LIST_SCORES, scores)
    return dialog, scores


def test_rating_focus_starts_on_skip_so_a_stray_ok_sends_nothing():
    dialog, _ = _rating()
    dialog.onInit()
    assert dialog.focused == BUTTON_SKIP


def test_a_chosen_start_score_is_focused_so_ok_sends_it():
    dialog, scores = _rating(start_score=8)
    dialog.onInit()
    assert dialog.focused == LIST_SCORES and scores.position == 7
    dialog.onClick(LIST_SCORES)
    assert dialog.result == 8 and dialog.close_reason == "score"


@pytest.mark.parametrize("start_score", [0, 11, -1])
def test_no_or_an_impossible_start_score_starts_on_skip(start_score):
    dialog, _ = _rating(start_score=start_score)
    dialog.onInit()
    assert dialog.focused == BUTTON_SKIP


def test_the_scores_run_one_to_ten_and_carry_their_word():
    dialog, scores = _rating()
    dialog.onInit()
    assert [item.getLabel() for item in scores.items] == [str(n) for n in range(1, 11)]
    assert all(item.getProperty("word") for item in scores.items)
    assert len({item.getProperty("word") for item in scores.items}) == 10


def test_the_question_and_counter_are_window_properties():
    dialog, _ = _rating(counter="2 of 3")
    dialog.onInit()
    assert dialog.getProperty("CW.Question") == "Anna, how was it?"
    assert dialog.getProperty("CW.Counter") == "2 of 3"
    assert dialog.getProperty("CW.Title") == "Example"


def test_ok_on_a_score_sends_it():
    dialog, scores = _rating()
    dialog.onInit()
    scores.position = 7
    dialog.onClick(LIST_SCORES)
    assert dialog.result == 8 and dialog.close_reason == "score"


def test_remove_sends_zero():
    dialog, _ = _rating()
    dialog.onInit()
    dialog.onClick(BUTTON_REMOVE_RATING)
    assert dialog.result == 0 and dialog.close_reason == "remove"


def test_skip_and_back_send_nothing():
    dialog, _ = _rating()
    dialog.onInit()
    dialog.onClick(BUTTON_SKIP)
    assert dialog.result is None and dialog.close_reason == "skip"
    other, _ = _rating()
    other.onInit()
    other.onAction(Action(92))
    assert other.result is None and other.close_reason == "back"


def test_rename_on_a_linked_viewer_does_nothing_and_other_actions_still_act():
    rows = (ViewerRow("anna"), ViewerRow("bob", linked=True))
    dialog, grid = _viewers(rows=rows)
    dialog.onInit()
    grid.position = 1
    dialog.onClick(BUTTON_RENAME)  # hidden in the skin, but a stray click must not rename
    assert dialog.result is None and dialog.closed == 0
    dialog.onClick(BUTTON_REMOVE)
    assert dialog.result == ViewersResult("remove", "bob")
    unlinked, grid = _viewers(rows=rows)
    unlinked.onInit()
    unlinked.onClick(BUTTON_RENAME)
    assert unlinked.result == ViewersResult("rename", "anna")


class _Radio:
    def __init__(self, selected: bool) -> None:
        self._selected = selected

    def isSelected(self) -> bool:
        return self._selected


def _setup(can_start: bool = True) -> Any:
    request = SetupRequest(heading="Start library sync", intro="intro", counts=("Anna: 1 films",), note="",
                           warnings=(), ratings_label="ratings", can_start=can_start)  # fmt: skip
    dialog: Any = SyncSetupDialog(SYNC_SETUP_XML, "/addon", "Default", "1080i")
    dialog.prepare(request, lambda i: {WINDOW_CANCEL: "Cancel", WINDOW_CLOSE: "Close"}.get(i, ""))
    return dialog


def test_setup_properties_are_set_before_kodi_opens_the_window():
    # Kodi decides which control can take the first focus from these, before onInit.
    dialog = _setup()
    assert dialog.getProperty("CW.CanStart") == "1" and dialog.getProperty("CW.CancelLabel") == "Cancel"


def test_setup_start_returns_the_ratings_choice():
    dialog = _setup()
    dialog.set_control(TOGGLE_RATINGS, _Radio(True))
    dialog.onInit()
    assert dialog.focused == BUTTON_SETUP_CANCEL
    dialog.onClick(BUTTON_START)
    assert dialog.result == SetupResult(start=True, existing_ratings=True)


def test_setup_without_start_offers_close_only():
    dialog = _setup(can_start=False)
    dialog.onInit()
    assert dialog.focused == BUTTON_SETUP_CLOSE and dialog.getProperty("CW.CancelLabel") == "Close"
    dialog.onClick(BUTTON_START)
    assert dialog.closed == 0
    dialog.onClick(BUTTON_SETUP_CLOSE)
    assert dialog.result == SetupResult(start=False)


class _Rows:
    def __init__(self) -> None:
        self.items: list[Any] = []
        self.position = 0

    def addItem(self, item: Any) -> None:
        self.items.append(item)

    def getSelectedPosition(self) -> int:
        return self.position


def _status(rows: tuple[StatusRow, ...], send: str = "Send existing ratings") -> Any:
    request = StatusRequest(heading="Library sync status", state="Up to date", tone="good", summary="",
                            counts=(), needs_you="Needs you", rows=rows, empty="Nothing needs you.", note="",
                            send_ratings=send)  # fmt: skip
    dialog: Any = SyncStatusDialog(SYNC_STATUS_XML, "/addon", "Default", "1080i")
    dialog.prepare(request, lambda i: "")
    dialog.set_control(STATUS_ROWS, _Rows())
    return dialog


def test_status_lists_the_rows_and_returns_the_chosen_key():
    dialog = _status((StatusRow("problem:0", "Another device syncs this library.", problem=True),
                      StatusRow("assign:a1", "Whose was this?")))  # fmt: skip
    dialog.onInit()
    rows = dialog.getControl(STATUS_ROWS)
    assert [i.getProperty("problem") for i in rows.items] == ["true", ""]
    assert dialog.focused == STATUS_ROWS and dialog.getProperty("CW.Empty") == ""
    rows.position = 1
    dialog.onClick(STATUS_ROWS)
    assert dialog.result == "assign:a1"


def test_status_with_nothing_to_do_focuses_close():
    dialog = _status(())
    dialog.onInit()
    assert dialog.focused == BUTTON_STATUS_CLOSE and dialog.getProperty("CW.Empty") == "Nothing needs you."
    dialog.onClick(BUTTON_SEND_RATINGS)
    assert dialog.result == SEND_RATINGS


def test_status_without_send_ratings_ignores_the_hidden_button():
    dialog = _status((), send="")
    dialog.onInit()
    dialog.onClick(BUTTON_SEND_RATINGS)
    assert dialog.closed == 0
    dialog.onClick(BUTTON_STATUS_CLOSE)
    assert dialog.result == ""


def test_a_read_only_list_has_one_close_button_where_done_would_be():
    request = ListRequest(heading="Shows and films with no owner", rows=SHOWS, count_one="1 title",
                          count_all="%s titles", read_only=True)  # fmt: skip
    dialog: Any = ListDialog("crosswatch-list.xml", "/addon", "Default", "1080i")
    dialog.prepare(request, START, lambda i: {WINDOW_CLOSE: "Close"}.get(i, ""))
    rows, edit = FakeRows(), FakeEdit()
    dialog.set_control(LIST_ROWS, rows)
    dialog.set_control(LIST_SEARCH, edit)
    dialog.onInit()
    assert dialog.getProperty("CW.ReadOnly") == "1" and dialog.getProperty("CW.DoneLabel") == "Close"
    dialog.onClick(LIST_ROWS)
    assert dialog.closed == 0
    dialog.onClick(BUTTON_PICK_DONE)
    assert dialog.result.action == "close"


def test_a_pick_list_keeps_its_done_button():
    dialog, _, _ = _pick()
    assert dialog.getProperty("CW.ReadOnly") == "" and dialog.getProperty("CW.DoneLabel") == PICK_TEXTS.get(
        WHO_WATCHED_DONE, ""
    )


def test_who_watched_asks_a_question_of_its_own():
    request = WhoWatchedRequest(title="Dune (2021)", subtitle="Rated on this device", poster="", names=("Anna",),
                                question="Whose rating was this?")  # fmt: skip
    dialog: Any = WhoWatchedDialog("crosswatch-who.xml", "/addon", "Default", "1080i")
    dialog.prepare(request, lambda i: "Who watched it?", lambda: False, lambda s: False)
    assert dialog.getProperty("CW.Question") == "Whose rating was this?"
