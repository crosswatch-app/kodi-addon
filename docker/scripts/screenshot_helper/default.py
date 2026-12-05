# SPDX-License-Identifier: GPL-2.0-only
"""Open one CrossWatch window with demo data, for docker/scripts/screenshots.py.

Development only, never shipped. It imports the installed add-on's own window classes, so a
screenshot shows exactly what the household sees, with the same font mapping.
"""

from __future__ import annotations

import json
import os
import sys

import xbmc
import xbmcaddon
import xbmcgui

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = xbmcaddon.Addon("service.crosswatch")
sys.path.insert(0, TARGET.getAddonInfo("path"))

from resources.lib.constants import ADDON_ID  # noqa: E402
from resources.lib.ui import skin_fonts, window  # noqa: E402
from resources.lib.ui.rating import RateRequest, counter_text, question_text  # noqa: E402
from resources.lib.ui.who_watched import WhoWatchedRequest  # noqa: E402


def _art(scene: dict) -> tuple[str, str, str]:
    """Title, poster and subtitle: from this Kodi's library when the scene names one."""
    if scene.get("library"):
        # Written by screenshots.py: a show and a film from this Kodi's library, so the
        # poster is real art.
        with open(os.path.join(HERE, "library.json"), encoding="utf-8") as handle:
            item = json.load(handle)[scene["library"]]
        return item["title"], item["poster"], scene["subtitle"].replace("{year}", str(item["year"] or ""))
    return scene["title"], scene["poster"], scene["subtitle"]


def _who_watched(scene: dict, path: str) -> None:
    title, poster, subtitle = _art(scene)
    request = WhoWatchedRequest(
        title=title,
        subtitle=subtitle,
        poster=poster,
        names=tuple(scene["names"]),
        preselect=tuple(scene["preselect"]),
        autoclose_seconds=scene["autoclose_seconds"],
    )
    monitor = xbmc.Monitor()
    dialog = window.WhoWatchedDialog(window.WHO_WATCHED_XML, path, "Default", "1080i")
    # A watch step that waits an hour holds the countdown at its first value, so the
    # screenshot is the same on every run; Kodi shutting down still ends it.
    dialog.prepare(request, TARGET.getLocalizedString, lambda: False, lambda seconds: monitor.waitForAbort(3600))
    try:
        dialog.doModal()
    finally:
        dialog.stop()


def _rate(scene: dict, path: str) -> None:
    title, poster, subtitle = _art(scene)
    localised = TARGET.getLocalizedString
    request = RateRequest(
        title=title,
        subtitle=subtitle,
        poster=poster,
        question=question_text(localised, scene["viewer"]),
        counter=counter_text(localised, *scene["counter"]),
        autoclose_seconds=scene["autoclose_seconds"],
    )
    monitor = xbmc.Monitor()
    dialog = window.RatingDialog(window.RATING_XML, path, "Default", "1080i")
    dialog.prepare(request, localised, lambda: False, lambda seconds: monitor.waitForAbort(3600))
    try:
        dialog.doModal()
    finally:
        dialog.stop()


DEMO_WHO = [("Anna", "Ben"), ("Chloe",), (), ("Ben",), ("Anna",), ("Anna", "Chloe"), ("Ben",), ()]


def _list(scene: dict, path: str) -> None:
    if scene.get("rows") == "playlists":
        _pick(scene, path)
        return
    if scene.get("rows") == "profiles":
        _profiles(scene, path)
        return
    if scene.get("rows") == "people":
        _people(scene, path)
        return
    raise ValueError(f"unknown list scene rows: {scene.get('rows')}")


# name, other viewers with it, flag (string id or 0), ticked
DEMO_PLAYLISTS = [
    ("Anna's shows", "", 0, True),
    ("Cartoons", "Ben", 0, True),
    ("Documentaries", "", 0, False),
    ("Family films", "Ben, Chloe", 0, False),
    ("Sci-fi", "", 0, False),
    ("Westerns", "", 0, False),
    ("Old favourites", "", 30058, True),
]


def _pick(scene: dict, path: str) -> None:
    from resources.lib.ui import list_window as lw

    text = TARGET.getLocalizedString
    rows = tuple(
        lw.ListRow(
            key=name, title=name, detail=text(30098).replace("%s", also) if also else "", tag=text(flag) if flag else ""
        )
        for name, also, flag, _ in DEMO_PLAYLISTS
    )
    request = lw.ListRequest(
        heading=text(30052).replace("%s", "Anna"),
        rows=rows,
        count_one=text(30059),
        count_all=text(30056),
        ticked=tuple(name for name, _, _, ticked in DEMO_PLAYLISTS if ticked),
    )
    dialog = window.PickListDialog(window.LIST_XML, path, "Default", "1080i")
    state = lw.ListState(search=scene["search"], position=scene.get("position", 0))
    dialog.prepare(request, state, text)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


def _confirm(scene: dict, path: str) -> None:
    dialog = window.ConfirmDialog(window.CONFIRM_XML, path, "Default", "1080i")
    dialog.prepare(scene["heading"], scene["message"], TARGET.getLocalizedString)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


def _profiles(scene: dict, path: str) -> None:
    from resources.lib.ui import list_window as lw

    text = TARGET.getLocalizedString
    rows = (
        lw.ListRow(key="Master user", title="Master user"),
        lw.ListRow(key="Kids", title="Kids", detail=text(30098).replace("%s", "Ben")),
        lw.ListRow(key="Old profile", title="Old profile", tag=text(30058)),
    )
    request = lw.ListRequest(
        heading=text(30114).replace("%s", "Anna"),
        rows=rows,
        count_one=text(30105),
        count_all=text(30106),
        ticked=("Kids", "Old profile"),
    )
    dialog = window.PickListDialog(window.LIST_XML, path, "Default", "1080i")
    dialog.prepare(request, lw.ListState(), text)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


def _people(scene: dict, path: str) -> None:
    from resources.lib.ui import list_window as lw

    text = TARGET.getLocalizedString
    request = lw.ListRequest(
        heading=text(30154),
        rows=(lw.ListRow("p1", "Anna"), lw.ListRow("p2", "Ben"), lw.ListRow("p3", "Chloe")),
        count_one=text(30156),
        count_all=text(30157),
        extra=text(30155),
    )
    dialog = window.PickListDialog(window.LIST_XML, path, "Default", "1080i")
    dialog.prepare(request, lw.ListState(search=scene["search"]), text)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


def _split(scene: dict, path: str) -> None:
    from resources.lib.ui import viewers_window as vw
    from resources.lib.ui.panel import PanelLine

    text = TARGET.getLocalizedString
    heads = (PanelLine(text(30107), heading=True), PanelLine(text(30108), heading=True))
    missing, none = text(30058), PanelLine(text(30113))

    def row(name, playlists, profiles=(), route="", linked=False):
        # A linked viewer's panel opens with the name-from-CrossWatch line, as panel_lines builds it.
        top = (PanelLine(text(30158)),) if linked else ()
        lines = (*top, heads[0], *(playlists or (none,)), heads[1], *(profiles or (none,)))
        return vw.ViewerRow(name, lines, route, linked)

    def line(name, tag=""):
        return PanelLine(name, tag=tag, warn=bool(tag))

    easytv = (
        "All Shows",
        "Continue Watching",
        "Season Premieres",
        "Show Premieres",
        "Start Fresh",
        "Cartoons for the weekend",
    )
    households = {
        "household": (
            row(
                "Anna", (line("Anna's shows"), line("Cartoons")), (line("Master user"),), vw.ROUTE_ACCEPTED, linked=True
            ),
            row("Ben", (line("Ben TV"), line("Old list", missing)), (), vw.ROUTE_REFUSED),
            row("Chloe", (line("Episodes", text(30122)),), (line("Kids"),)),
        ),
        "long": (
            row(
                "Anna",
                tuple(line(f"EasyTV - TVShow - {n}") for n in easytv),
                (line("Master user"), line("Kids")),
                vw.ROUTE_ACCEPTED,
            ),
            row("Ben", (line("Ben TV"),), (), vw.ROUTE_ACCEPTED),
        ),
        "many": tuple(
            row(n, (line(f"{n}'s shows"),), (), vw.ROUTE_ACCEPTED)
            for n in ("Anna", "Ben", "Chloe", "David", "Emma", "Finn", "Gina", "Hugo", "Ivy")
        ),
        "none": (),
    }
    rows = households[scene["viewers"]]
    count = (text(30102) if len(rows) == 1 else text(30103).replace("%s", str(len(rows)))) if rows else ""
    request = vw.ViewersRequest(
        heading=text(30010),
        count=count,
        rows=rows,
        more=text(30121),
        route_ok=text(30119),
        route_missing=text(30120),
    )
    dialog = window.ViewersDialog(window.VIEWERS_XML, path, "Default", "1080i")
    dialog.prepare(request, scene["key"], text)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


class _Words:
    """The add-on's own strings, for the screen's row builder."""

    def localised(self, string_id: int) -> str:
        return TARGET.getLocalizedString(string_id)


def _remembered(scene: dict, path: str) -> None:
    from resources.lib import remembered
    from resources.lib.models import Viewer
    from resources.lib.storage import RememberedAnswer
    from resources.lib.ui import list_window as lw

    with open(os.path.join(HERE, "library.json"), encoding="utf-8") as handle:
        shows = json.load(handle)["shows"]
    viewers = [Viewer(name=n) for n in ("Anna", "Ben", "Chloe")]
    library = {
        f"show:tvdb:{i}": remembered.Show(show["title"], show["year"], i, show["poster"])
        for i, show in enumerate(shows)
    }
    entries = {
        f"show:tvdb:{i}": RememberedAnswer(viewers=DEMO_WHO[i % 8] or ("Dora",), title=show["title"], year=show["year"])
        for i, show in enumerate(shows)
    }
    # An answer stored against Kodi's database id, which now holds another show.
    library["tvshow:900"] = remembered.Show(shows[5]["title"], shows[5]["year"], 900, shows[5]["poster"])
    entries["tvshow:900"] = RememberedAnswer(viewers=("Ben",), title="Old Name", year=2015)
    entries["show:tvdb:999"] = RememberedAnswer(viewers=("Chloe",), title="Gone Show", year=2001)
    covers = {"show:tvdb:3": (("Anna", "Cartoons"), ("Ben", "Family evenings"))}
    words = _Words()
    rows = remembered.build_rows(entries, library, viewers, words, covers)
    more = words.localised(30121)
    request = lw.ListRequest(
        heading=words.localised(30035),
        rows=tuple(remembered._list_row(row, more) for row in rows),
        count_one=words.localised(30097),
        count_all=words.localised(30090),
        filters=remembered.viewer_filters(words, viewers),
        bulk_all=words.localised(30092),
        bulk_shown=words.localised(30093),
    )
    dialog = window.RememberedDialog(window.REMEMBERED_XML, path, "Default", "1080i")
    dialog.prepare(request, lw.ListState(search=scene["search"], key=scene["key"]), TARGET.getLocalizedString)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


def _sync_setup(scene: dict, path: str) -> None:
    from resources.lib.models import Viewer
    from resources.lib.sync import screens
    from resources.lib.sync.counts import Counts

    text = TARGET.getLocalizedString
    viewers = [Viewer(name="Anna", sync_id="kv-a"), Viewer(name="Tom", sync_id="kv-t")]
    counts = Counts(
        shows={"kv-a": set(range(48)), "kv-t": set(range(31))},
        films={"kv-a": 12},
        shared_shows=set(range(22)),
        shared_films=340,
        unowned_shows=set(range(9)),
    )
    request = screens.setup_request(
        text,
        viewers,
        counts,
        again=scene.get("again", False),
        trakt=scene.get("trakt", False),
        insecure=scene.get("insecure", False),
        unreadable=tuple(scene.get("unreadable", ())),
    )
    dialog = window.SyncSetupDialog(window.SYNC_SETUP_XML, path, "Default", "1080i")
    dialog.prepare(request, text)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


def _sync_status(scene: dict, path: str) -> None:
    from resources.lib.models import Viewer
    from resources.lib.sync import screens
    from resources.lib.sync.files import StatusFile

    text = TARGET.getLocalizedString
    viewers = [Viewer(name="Anna", sync_id="kv-a"), Viewer(name="Tom", sync_id="kv-t")]
    counts = {"viewers": {"kv-a": [48, 12], "kv-t": [31, 0]}, "shared": [22, 340], "unowned": [9, 0]}
    assignments = [
        {"id": "a1", "title": "The Office S02E03", "group": "history"},
        {"id": "a2", "title": "Dune (2021)", "group": "ratings"},
    ]
    if scene["status"] == "problems":
        status = StatusFile(
            state="waiting",
            reason="library_has_sync_device",
            last_upload="2026-11-19T21:14:00Z",
            waiting_changes=37,
            counts=counts,
            unowned_titles=["Some Show"],
            unreadable_playlists=["Anna's shows"],
            per_viewer={"kv-t": "viewer_unknown"},
            dropped_marks=3,
            assignments=assignments[:1],
        )
    else:
        status = StatusFile(
            state="settled",
            last_upload="2026-11-20T09:58:00Z",
            counts=counts,
            unowned_titles=["Some Show"],
            mass_ratings=142,
            assignments=assignments,
        )
    request = screens.status_request(
        text,
        status,
        viewers,
        now_utc="2026-11-20T10:00:00Z",
        insecure=scene["status"] == "problems",
        address_changed=False,
    )
    dialog = window.SyncStatusDialog(window.SYNC_STATUS_XML, path, "Default", "1080i")
    dialog.prepare(request, text)
    try:
        dialog.doModal()
    finally:
        dialog.stop()


WINDOWS = {
    window.SYNC_STATUS_XML: _sync_status,
    window.SYNC_SETUP_XML: _sync_setup,
    window.WHO_WATCHED_XML: _who_watched,
    window.LIST_XML: _list,
    window.CONFIRM_XML: _confirm,
    window.VIEWERS_XML: _split,
    window.REMEMBERED_XML: _remembered,
    window.RATING_XML: _rate,
}


def main() -> None:
    with open(os.path.join(HERE, "scenes.json"), encoding="utf-8") as handle:
        scene = json.load(handle)[sys.argv[1]]
    backdrop = xbmcgui.WindowXML("screenshot-backdrop.xml", HERE, "Default", "1080i")
    backdrop.show()
    try:
        WINDOWS[scene["window"]](scene, skin_fonts.ensure_generated(ADDON_ID))
    finally:
        backdrop.close()


main()
