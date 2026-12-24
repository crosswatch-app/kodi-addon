from __future__ import annotations

import json

import pytest

from resources.lib.plugin_ids import PublishedIds, parse

SHOW_A = json.dumps({"tmdb": 1419, "imdb": "tt1219024", "tvdb": 83462})
SHOW_B = json.dumps({"tmdb": 100, "imdb": "tt0000100"})


def test_keeps_only_tmdb_imdb_and_tvdb_as_text():
    raw = json.dumps({"tmdb": 1419, "imdb": "tt1219024", "tvdb": "083462", "slug": "a-show", "trakt": 7})
    assert parse(raw) == {"tmdb": "1419", "imdb": "tt1219024", "tvdb": "83462"}


@pytest.mark.parametrize(
    "value",
    [None, "", "None", "null", 0, "0", "-1", -1, True, 1.5, [1], {"a": 1}, "\u0661\u0662", "9" * 65, "12a"],
)
def test_a_value_that_is_no_number_is_dropped(value):
    assert parse(json.dumps({"tmdb": value, "tvdb": 5})) == {"tvdb": "5"}


@pytest.mark.parametrize("value", [None, "", "None", 1219024, "1219024", "tt", "ttx1", "tt" + "1" * 63, "kitsu:1"])
def test_a_value_that_is_no_imdb_id_is_dropped(value):
    assert parse(json.dumps({"imdb": value})) == {}


@pytest.mark.parametrize(
    "raw",
    ["", "not json", "[1]", '"tt1"', "null", "[" * 4000, json.dumps({"tmdb": 5, "pad": "x" * 5000})],
)
def test_anything_but_a_reasonable_json_object_gives_nothing(raw):
    assert parse(raw) == {}


def test_a_new_value_is_accepted_but_not_confirmed():
    judged = PublishedIds("").judge(SHOW_A, "Show A", {"tmdb": "999"})
    assert judged.ids["tmdb"] == "1419"
    assert not judged.confirmed


@pytest.mark.parametrize("own", [{"tmdb": "1419"}, {"TVDB": "83462"}, {"imdb": "tt1219024"}, {"unknown": "tt1219024"}])
def test_an_id_the_item_carries_confirms_even_a_leftover(own):
    assert PublishedIds(SHOW_A).judge(SHOW_A, None, own).confirmed


@pytest.mark.parametrize("own", [{"unknown": "1419"}, {"tvdb": "1419"}, {"tmdb": ""}, None, "tt1219024"])
def test_a_number_under_another_key_confirms_nothing(own):
    assert not PublishedIds("").judge(SHOW_A, "Show A", own).confirmed


def test_a_value_present_when_the_service_starts_is_a_leftover():
    assert PublishedIds(SHOW_A).judge(SHOW_A, "Show B", {}).ids == {}


def test_the_next_episode_of_the_show_may_publish_the_same_value():
    published = PublishedIds("")
    published.commit(SHOW_A, "Show A")
    assert published.judge(SHOW_A, "Show A", {}).ids
    assert published.judge(SHOW_A, "Show B", {}).ids == {}


def test_two_missing_titles_are_no_match():
    published = PublishedIds("")
    published.commit(SHOW_A, None)
    assert published.judge(SHOW_A, None, {}).ids == {}


def test_a_refused_value_stays_refused_and_a_new_one_is_accepted():
    published = PublishedIds("")
    published.commit(SHOW_A, "Show A")
    for _ in range(2):
        assert published.judge(SHOW_A, "Show B", {}).ids == {}
    assert published.judge(SHOW_B, "Show B", {}).ids == {"tmdb": "100", "imdb": "tt0000100"}


def test_what_plays_over_a_leftover_does_not_become_its_owner():
    published = PublishedIds("")
    published.commit(SHOW_A, "Show A")
    published.commit(SHOW_A, "Show B")
    assert published.judge(SHOW_A, "Show B", {}).ids == {}
    assert published.judge(SHOW_A, "Show A", {}).ids


def test_a_number_that_matches_beside_an_imdb_id_that_does_not_confirms_nothing():
    own = {"tmdb": "1419", "imdb": "tt99"}
    assert not PublishedIds("").judge(SHOW_A, "Show B", own).confirmed
    left_over = PublishedIds("")
    left_over.commit(SHOW_A, "Show A")
    assert left_over.judge(SHOW_A, "Show B", own).ids == {}


def test_a_number_alone_does_not_outweigh_another_shows_leftover():
    published = PublishedIds("")
    published.commit(SHOW_A, "Show A")
    assert published.judge(SHOW_A, "Show B", {"tmdb": "1419"}).ids == {}
    assert published.judge(SHOW_A, "Show A", {"tmdb": "1419"}).confirmed
    assert published.judge(SHOW_A, "Show B", {"imdb": "tt1219024"}).confirmed
