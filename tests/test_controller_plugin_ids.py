"""The start of an episode a plugin plays: it waits for the show's ids, and loses nothing."""

from __future__ import annotations

import json

import pytest

from resources.lib.config import Settings
from resources.lib.constants import FILE_CHANGE_GRACE_SECONDS, PLUGIN_IDS_IDLE_SECONDS, PLUGIN_IDS_WAIT_SECONDS
from resources.lib.models import Viewer
from resources.lib.payload import build_payload
from resources.lib.plugin_ids import IDS_PROPERTY
from tests.test_controller import DEVICE, EPISODE, Collector, _controller, _kodi

SHOW_A = {"tmdb": "1419", "imdb": "tt1219024"}
SHOW_B = {"tmdb": "100", "imdb": "tt0000100"}
TWO = [Viewer(name="anna"), Viewer(name="bob")]


def _item(title="Show A", uniqueid=None, **changes):
    return {
        "item": {
            "type": "episode",
            "title": "An episode",
            "showtitle": title,
            "season": 1,
            "episode": 2,
            "year": 2026,
            "tvshowid": -1,
            "file": f"plugin://plugin.video.example/{title}",
            "uniqueid": {} if uniqueid is None else uniqueid,
            **changes,
        }
    }


class Rig:
    def __init__(self, tmp_path, viewers=None, left_over=None, settings=None):
        self.now = 1000.0
        self.item = _item()
        self.sent = Collector()
        self.kodi = _kodi([], overrides={"Player.GetItem": lambda params: self.item})
        self.kodi.playing = False
        self.publish(left_over)
        self.controller = _controller(
            tmp_path, self.kodi, viewers or [Viewer(name="anna")], self.sent, settings, monotonic=lambda: self.now
        )

    def publish(self, ids):
        self.kodi.window_properties[IDS_PROPERTY] = json.dumps(ids) if ids else ""

    def play(self, item, ids=None):
        self.switch(item)
        if ids is not None:
            self.publish(ids)
        self.kodi.playing = True
        self.controller.on_av_started()

    def switch(self, item):
        """Kodi moves to another item; its callback is still to come."""
        self.item = item
        self.kodi.current_file = item["item"]["file"]

    def tick(self, seconds=1.0):
        self.now += seconds
        self.controller.on_tick()

    def stop(self, completed=False):
        self.kodi.playing = False
        self.controller.on_stopped(completed=completed)
        self.tick()

    @property
    def kinds(self):
        return self.sent.kinds()

    def ids(self, index=-1):
        return build_payload(self.sent.playback()[index], DEVICE)["media"].get("ids")


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_published_ids_go_out_as_show_ids_from_the_start(rig):
    rig.play(_item(uniqueid={"tmdb": "1419", "tvdb": "83462"}), SHOW_A)
    rig.stop()
    assert rig.kinds == ["start", "stop"]
    assert rig.ids(0) == rig.ids(1) == {"tmdb_show": "1419", "imdb_show": "tt1219024"}


def test_real_episode_ids_go_out_beside_the_show_ids(rig):
    rig.play(_item(uniqueid={"tmdb": "62085"}), SHOW_A)
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024", "tmdb": "62085"}


def test_ids_published_just_after_the_start_are_waited_for(rig):
    rig.play(_item(uniqueid={"tmdb": "1419"}))
    assert rig.kinds == []
    rig.publish(SHOW_A)
    rig.tick()
    rig.tick()
    rig.tick()
    assert rig.kinds == ["start"]
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024"}


def test_without_published_ids_the_start_goes_out_after_the_wait(rig):
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.tick(PLUGIN_IDS_WAIT_SECONDS - 0.5)
    assert rig.kinds == []
    rig.tick()
    assert rig.kinds == ["start"]
    assert rig.ids() == {"tmdb": "62085"}


def test_library_playback_does_not_wait(rig):
    rig.play(EPISODE)
    assert rig.kinds == ["start"]


def test_an_untyped_video_counts_only_with_ids(rig):
    rig.play(_item(type="unknown"))
    rig.tick(5)
    assert rig.kinds == []
    rig.stop()
    rig.play(_item(type="unknown"), SHOW_A)
    assert rig.kinds == ["start"]


@pytest.mark.parametrize("completed", [False, True])
def test_a_stop_during_the_wait_loses_nothing(rig, completed):
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.stop(completed=completed)
    assert rig.kinds == ["start", "stop"]
    assert rig.sent.playback()[-1].completed is completed
    assert rig.sent.playback()[-1].position_ms == (rig.kodi.duration_ms if completed else rig.kodi.position_ms)


def test_shutdown_during_the_wait_loses_nothing(rig):
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.controller.on_abort()
    assert rig.kinds == ["start", "stop"]


def test_playback_that_ends_without_a_callback_loses_nothing(rig):
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.kodi.playing = False
    rig.tick()
    rig.tick()
    assert rig.kinds == ["start", "stop"]


def test_the_next_item_starting_during_the_wait_gets_one_start_of_its_own(rig):
    rig.play(_item("Show A", uniqueid={"tmdb": "62085"}))
    # Kodi already plays the next item, a library episode, and its callback is still to come.
    rig.switch(EPISODE)
    rig.publish(SHOW_B)
    rig.tick()
    assert rig.kinds == []
    rig.controller.on_av_started()
    rig.tick()
    assert rig.kinds == ["start", "stop", "start"]
    assert [rig.ids(n) for n in range(3)] == [{"tmdb": "62085"}, {"tmdb": "62085"}, {"tvdb_show": "83462"}]


def test_ids_left_by_an_earlier_show_are_not_used(rig):
    rig.play(_item("Show A"), SHOW_A)
    rig.stop()
    rig.play(EPISODE)
    rig.tick(5)
    rig.stop()
    rig.play(_item("Show B", uniqueid={"tmdb": "62085"}))
    rig.tick()
    rig.tick(5)
    assert rig.ids() == {"tmdb": "62085"}


def test_the_next_episode_of_the_show_uses_the_same_ids(rig):
    for _ in range(2):
        rig.play(_item("Show A"), SHOW_A)
        rig.tick(5)
        rig.stop()
    assert rig.kinds == ["start", "stop", "start", "stop"]
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024"}


def test_ids_published_during_the_wait_are_a_leftover_for_the_next_show(rig):
    rig.play(_item("Show A", uniqueid={"tmdb": "1"}))
    rig.publish(SHOW_A)
    rig.tick()
    rig.stop()
    rig.play(_item("Show B", uniqueid={"tmdb": "2"}))
    rig.tick(5)
    assert rig.ids() == {"tmdb": "2"}


def test_a_leftover_from_before_the_service_started_credits_nobody(tmp_path):
    rig = Rig(tmp_path, TWO, left_over=SHOW_A)
    rig.controller._memory.remember("show:tmdb:1419", ("bob",), "Show A", None)
    rig.controller._memory.remember("show:tmdb:100", ("anna",), "Show B", None)
    rig.play(_item("Show B", uniqueid={"tmdb": "62085"}))
    assert rig.kinds == []
    rig.publish(SHOW_B)
    rig.tick()
    [start] = rig.sent.playback()
    assert start.viewers == ("anna",)
    assert rig.ids() == {"tmdb_show": "100", "imdb_show": "tt0000100", "tmdb": "62085"}


def test_the_answer_is_remembered_for_the_show(tmp_path):
    rig = Rig(tmp_path, TWO)
    rig.kodi.who_watched_answer = ("bob",)
    rig.play(_item(), SHOW_A)
    rig.stop()
    assert rig.sent.playback()[-1].viewers == ("bob",)
    rig.play(_item(episode=3), SHOW_A)
    assert rig.sent.playback()[-1].viewers == ("bob",)
    assert len(rig.kodi.who_watched_calls) == 1


def test_a_pause_during_the_wait_follows_the_start(rig):
    rig.play(_item(uniqueid={"tmdb": "1419"}))
    rig.controller.on_paused()
    rig.publish(SHOW_A)
    rig.tick()
    rig.tick(120)
    assert rig.kinds == ["start", "pause"]


def test_paused_at_the_deadline(rig):
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.controller.on_paused()
    rig.tick(5)
    assert rig.kinds == ["start", "pause"]


def test_pause_and_resume_during_the_wait_leave_only_the_start(rig):
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.controller.on_paused()
    rig.controller.on_resumed()
    rig.tick(5)
    assert rig.kinds == ["start"]


def test_a_pause_does_not_outlive_its_playback(rig):
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.controller.on_paused()
    rig.play(EPISODE)
    rig.tick()
    assert rig.kinds[-1] == "start"


def test_an_unreadable_property_costs_only_the_ids(rig):
    rig.kodi.window_property_raises = True
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.tick(5)
    rig.stop()
    rig.play(EPISODE)
    assert rig.kinds == ["start", "stop", "start"]


def test_ratings_left_by_a_binge_are_asked_after_an_untyped_video(tmp_path):
    settings = Settings(rating_at_end=True, rating_kinds=frozenset({"episode"}))
    rig = Rig(tmp_path, settings=settings)
    rig.kodi.rate_answers = [8]
    rig.play(_item(), SHOW_A)
    rig.kodi.position_ms = rig.kodi.duration_ms
    rig.tick()
    rig.play(_item("", type="unknown", file="other"))
    rig.tick(5)
    assert rig.kodi.rate_requests == []
    rig.stop()
    rig.tick()
    assert len(rig.kodi.rate_requests) == 1


# --- which item is playing ----------------------------------------------------


def test_ids_published_long_after_the_start_are_a_leftover_for_the_next_show(rig):
    rig.play(_item("Show A", uniqueid={"tmdb": "1"}))
    rig.tick(5)
    rig.publish(SHOW_A)
    rig.tick()
    rig.tick()
    rig.stop()
    rig.play(_item("Show B", uniqueid={"tmdb": "2"}))
    rig.tick(5)
    assert rig.ids() == {"tmdb": "2"}


def test_the_next_items_position_never_reaches_the_item_before_it(rig):
    rig.kodi.position_ms = 200_000
    rig.play(_item("Show A", uniqueid={"tmdb": "1"}))
    rig.switch(_item("Show B", uniqueid={"tmdb": "2"}))
    rig.kodi.position_ms = 1_300_000
    rig.tick(4)
    rig.controller.on_paused()
    rig.controller.on_resumed()
    rig.controller.on_seek()
    rig.controller.on_av_started()
    [stop] = [e for e in rig.sent.playback() if e.kind == "stop"]
    assert (stop.position_ms, stop.completed) == (200_000, False)


def test_a_library_item_is_not_sampled_from_the_next_item_either(rig):
    rig.kodi.position_ms = 200_000
    rig.play(EPISODE)
    rig.switch(_item("Show B"))
    rig.kodi.position_ms = 1_300_000
    rig.tick()
    rig.controller.on_av_started()
    [stop] = [e for e in rig.sent.playback() if e.kind == "stop"]
    assert (stop.position_ms, stop.completed) == (200_000, False)


def test_a_file_that_changes_without_a_new_start_is_still_the_same_playback(rig):
    rig.play(EPISODE)
    rig.kodi.current_file = "nfs://nas/tv/part2.mkv"
    rig.kodi.position_ms = 900_000
    rig.tick()
    rig.tick(FILE_CHANGE_GRACE_SECONDS)
    rig.stop()
    assert rig.sent.playback()[-1].position_ms == 900_000


def test_ids_the_next_item_published_are_not_taken_for_the_current_items(rig):
    rig.play(EPISODE)
    rig.switch(_item("Show B"))
    rig.publish(SHOW_B)
    rig.tick()
    rig.controller.on_av_started()
    assert rig.ids() == {"tmdb_show": "100", "imdb_show": "tt0000100"}


def test_ids_published_just_before_the_item_changes_are_the_next_items(rig):
    rig.play(EPISODE)
    rig.tick(5)
    rig.publish(SHOW_B)
    rig.tick()
    rig.play(_item("Show B"))
    assert rig.ids() == {"tmdb_show": "100", "imdb_show": "tt0000100"}


def test_a_seek_and_pause_during_the_wait_are_kept_by_a_stop_before_the_next_tick(rig):
    rig.kodi.position_ms = 200_000
    rig.play(_item(uniqueid={"tmdb": "62085"}))
    rig.kodi.position_ms = 700_000
    rig.controller.on_seek()
    rig.controller.on_paused()
    rig.stop()
    assert [(e.kind, e.position_ms) for e in rig.sent.playback()] == [
        ("start", 700_000),
        ("pause", 700_000),
        ("stop", 700_000),
    ]


def test_a_rating_carries_the_same_ids(tmp_path):
    rig = Rig(tmp_path, settings=Settings(rating_kinds=frozenset({"episode"})))
    rig.kodi.rate_answers = [8]
    rig.play(_item(uniqueid={"tmdb": "62085"}), SHOW_A)
    rig.stop(completed=True)
    assert rig.kinds == ["start", "stop", "rate"]
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024", "tmdb": "62085"}


def _start_without_ids(rig, title):
    """Play an episode whose plugin publishes nothing, past the wait for its ids."""
    rig.play(_item(title, uniqueid={"tmdb": "62085"}))
    for _ in range(4):
        rig.tick()


def test_ids_of_a_video_that_failed_to_start_are_not_used(rig):
    rig.publish(SHOW_A)
    # Kodi reports a failed start as a stop without a start.
    rig.stop()
    _start_without_ids(rig, "Show B")
    assert rig.kinds == ["start"]
    assert rig.ids() == {"tmdb": "62085"}


def test_trying_again_after_a_failed_start_uses_ids_the_item_confirms(rig):
    rig.publish(SHOW_A)
    rig.stop()
    rig.play(_item(uniqueid={"tmdb": "1419"}), SHOW_A)
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024"}


def test_trying_the_next_episode_again_after_a_failed_start_uses_the_shows_ids(rig):
    rig.play(_item(), SHOW_A)
    rig.stop()
    rig.stop()
    rig.play(_item(), SHOW_A)
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024"}


def test_ids_that_were_there_long_before_the_start_are_not_used(rig):
    rig.tick()
    rig.publish(SHOW_A)
    rig.tick()
    rig.tick(PLUGIN_IDS_IDLE_SECONDS)
    _start_without_ids(rig, "Show B")
    assert rig.ids() == {"tmdb": "62085"}


def test_ids_published_shortly_before_the_start_are_used_after_a_long_idle_time(rig):
    rig.tick(PLUGIN_IDS_IDLE_SECONDS * 5)
    rig.publish(SHOW_A)
    rig.tick()
    rig.tick(PLUGIN_IDS_IDLE_SECONDS - 1)
    rig.play(_item())
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024"}


def test_a_video_that_takes_long_to_open_keeps_its_ids(rig):
    rig.tick()
    rig.publish(SHOW_A)
    rig.tick()
    rig.kodi.playing = True
    rig.tick(PLUGIN_IDS_IDLE_SECONDS * 2)
    rig.play(_item())
    assert rig.ids() == {"tmdb_show": "1419", "imdb_show": "tt1219024"}


def test_a_late_stop_callback_does_not_refuse_the_next_items_ids(rig):
    rig.play(_item(), SHOW_A)
    rig.kodi.playing = False
    rig.tick()
    rig.publish(SHOW_B)
    rig.controller.on_stopped(completed=True)
    rig.play(_item("Show B"))
    assert rig.ids() == {"tmdb_show": "100", "imdb_show": "tt0000100"}
