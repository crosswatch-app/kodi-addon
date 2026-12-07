from __future__ import annotations

import pytest

from resources.lib import log as logmod
from resources.lib.media import MediaResolver, strip_credentials
from tests.fakes import FakeKodi

EPISODE_ITEM = {
    "item": {
        "id": 5,
        "type": "episode",
        "title": "Example episode",
        "showtitle": "Just an example",
        "season": 1,
        "episode": 1,
        "year": 2026,
        "tvshowid": 42,
        "file": "nfs://nas/tv/S01E01.mkv",
        "uniqueid": {"unknown": "12345"},
    }
}
SHOW_DETAILS = {"tvshowdetails": {"uniqueid": {"tmdb": "1419", "tvdb": "83462", "imdb": "tt1219024"}}}


def _kodi(item=None, show=None, extra=None):
    handlers = {
        "Player.GetActivePlayers": lambda params: {"result": [{"playerid": 1, "type": "video"}]},
        "Player.GetItem": lambda params: item if item is not None else EPISODE_ITEM,
        "VideoLibrary.GetTVShowDetails": lambda params: show if show is not None else SHOW_DETAILS,
    }
    handlers.update(extra or {})
    return FakeKodi(rpc_handlers=handlers)


def test_strips_smb_credentials():
    assert strip_credentials("smb://user:pass@nas/media/x.mkv") == "smb://nas/media/x.mkv"


def test_strips_nfs_credentials():
    assert strip_credentials("nfs://user:pass@nas/tv/x.mkv") == "nfs://nas/tv/x.mkv"


def test_leaves_a_clean_path_alone():
    assert strip_credentials("nfs://nas/tv/x.mkv") == "nfs://nas/tv/x.mkv"


def test_leaves_a_plugin_url_alone():
    url = "plugin://plugin.video.plexkodiconnect/tvshows/3595/"
    assert strip_credentials(url) == url


def test_redacts_a_credential_carried_in_a_query_string():
    assert strip_credentials("https://cdn/media.mkv?token=s3cret") == "https://cdn/media.mkv?<redacted>"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("https://host/play?name=a..b&token=secret", "https://host/play?<redacted>"),
        ("http://host/s.mkv?x=1...&api_key=secret", "http://host/s.mkv?<redacted>"),
        ("http://h/p?title=My Show&token=secret", "http://h/p?<redacted>"),
        ("http://h/s.mkv?token=secret.", "http://h/s.mkv?<redacted>"),
        ("http://h/s.mkv?flag&token=secret", "http://h/s.mkv?<redacted>"),
        ("http://h/s.mkv#access_token=secret", "http://h/s.mkv#<redacted>"),
        ("http://h/s.mkv?a=1#access_token=secret", "http://h/s.mkv?<redacted>"),
        ("smb://user:pass@nas/media/x.mkv?token=secret", "smb://nas/media/x.mkv?<redacted>"),
    ],
)
def test_redacts_the_whole_query_whatever_it_contains(path, expected):
    assert strip_credentials(path) == expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            "https://host/live.m3u8|User-Agent=Kodi&Authorization=Bearer abc",
            "https://host/live.m3u8|<redacted>",
        ),
        ("https://host/a.mkv?x=1|Cookie=s=1", "https://host/a.mkv?<redacted>|<redacted>"),
        ("smb://user:pass@nas/tv/x.mkv|Cookie=s=1", "smb://nas/tv/x.mkv|<redacted>"),
    ],
)
def test_redacts_request_headers_after_a_pipe(path, expected):
    assert strip_credentials(path) == expected


def test_redacts_credentials_of_a_url_nested_in_the_path():
    got = strip_credentials("http://proxy/fetch/http://user:pass@inner/file.mkv")
    assert "pass" not in got
    assert got == "http://proxy/fetch/http://<redacted>@inner/file.mkv"


def test_redacts_a_url_nested_in_a_pipe_option_value():
    got = strip_credentials("https://host/a.mkv|Referer=http://user:pass@inner/page?token=secret")
    assert "pass" not in got
    assert "secret" not in got


def test_leaves_a_pipe_in_a_filename_alone():
    path = "nfs://nas/tv/Show|Special.mkv"
    assert strip_credentials(path) == path


def test_an_unparseable_url_still_loses_its_query():
    assert strip_credentials("http://[bad/x.mkv?token=secret") == "http://[bad/x.mkv?<redacted>"


@pytest.mark.parametrize(
    "path",
    [
        "https://cdn/tv/S01E01.mkv",
        "nfs://nas/tv/Doctor.Who/S01E01.Are.You.My.Mummy?.mkv",
        "smb://nas/tv/Episode #1.mkv",
        "/media/tv/Show/S01E01?.mkv",
        r"C:\media\Whats.Up.Doc?.mkv",
    ],
)
def test_leaves_a_path_without_a_key_value_query_unchanged(path):
    assert strip_credentials(path) == path


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("zip://smb%3a%2f%2fuser%3apass%40nas%2ftv%2fa.zip/a.mkv", "zip://smb%3a%2f%2fnas%2ftv%2fa.zip/a.mkv"),
        (
            "rar://smb%3a%2f%2fuser%3apass%40nas%2ftv%2fshow.rar/ep.mkv",
            "rar://smb%3a%2f%2fnas%2ftv%2fshow.rar/ep.mkv",
        ),
        # The archive's own password rides as the user part of the archive URL.
        ("rar://secret@smb%3a%2f%2fuser%3apass%40nas%2fshow.rar/ep.mkv", "rar://smb%3a%2f%2fnas%2fshow.rar/ep.mkv"),
        (
            "iso9660://smb%3a%2f%2fDOMAIN%3buser%3apass%40nas%2fdisc.iso/VIDEO_TS/VTS_01_1.VOB",
            "iso9660://smb%3a%2f%2fnas%2fdisc.iso/VIDEO_TS/VTS_01_1.VOB",
        ),
        (
            "bluray://smb%3a%2f%2fuser%3apass%40nas%2fFilm%20(2020)%2f/BDMV/PLAYLIST/00800.mpls",
            "bluray://smb%3a%2f%2fnas%2fFilm%20(2020)%2f/BDMV/PLAYLIST/00800.mpls",
        ),
        # A zip inside a rar: the parent of the parent is encoded twice.
        (
            "rar://zip%3a%2f%2fsmb%253a%252f%252fuser%253apass%2540nas%252ftv%252fouter.zip%2finner.rar/ep.mkv",
            "rar://zip%3a%2f%2fsmb%253a%252f%252fnas%252ftv%252fouter.zip%2finner.rar/ep.mkv",
        ),
        (
            "zip://https%3a%2f%2fcdn%2fa.zip%3ftoken%3dsecret/a.mkv",
            "zip://https%3a%2f%2fcdn%2fa.zip%3f%3credacted%3e/a.mkv",
        ),
    ],
)
def test_strips_credentials_from_the_url_an_archive_path_encodes(path, expected):
    assert strip_credentials(path) == expected


@pytest.mark.parametrize(
    "path",
    [
        "zip://smb%3a%2f%2fnas%2ftv%2fa.zip/a.mkv",
        "zip://%2fstorage%2ftv%2fa.zip/a.mkv",
        # Left exactly as Kodi wrote it, escapes and all, when there is nothing to strip.
        "rar://smb%3A%2F%2Fnas%2Fmy+show.rar/ep.mkv",
        "udf://%2fmedia%2fdisc.iso/BDMV/STREAM/00001.m2ts",
    ],
)
def test_leaves_an_archive_path_without_credentials_unchanged(path):
    assert strip_credentials(path) == path


def test_a_query_string_credential_never_reaches_the_model():
    item = {"item": {**EPISODE_ITEM["item"], "file": "https://cdn/tv/S01E01.mkv?token=s3cret"}}
    media = MediaResolver(_kodi(item=item)).resolve().media
    assert media is not None
    assert "s3cret" not in (media.file or "")


def test_resolves_an_episode_with_show_ids_from_the_parent():
    media = MediaResolver(_kodi()).resolve().media
    assert media is not None
    assert media.media_type == "episode"
    assert media.show_library_id == 42
    assert (media.season, media.episode) == (1, 1)
    assert media.title == "Just an example"
    assert media.episode_title == "Example episode"
    assert media.show_ids == {"tmdb": "1419", "tvdb": "83462", "imdb": "tt1219024"}


def test_placeholder_id_values_are_dropped_rather_than_sent_as_ids():
    """Captured from a real library: a scraper had written the string "None" into uniqueid.

    Kodi returned {"imdb": "None", "tvdb": "None", "tvmaze": "43665", "tvrage": "None"} for
    a show, and the addon sent imdb_show="None" on the wire. It looks like an id, so the
    no-usable-id gate passes it and the receiver tries to route on it.
    """
    show = {"tvshowdetails": {"uniqueid": {"imdb": "None", "tvdb": "none", "tvmaze": "43665", "tvrage": "NULL"}}}
    media = MediaResolver(_kodi(show=show)).resolve().media
    assert media is not None
    assert media.show_ids == {"tvmaze": "43665"}


def test_an_item_whose_every_id_is_a_placeholder_has_no_ids_at_all():
    """So the no-usable-id gate can see it for what it is, rather than sending junk."""
    show = {"tvshowdetails": {"uniqueid": {"imdb": "None", "tvdb": "", "tvrage": "0"}}}
    item = {"item": {**EPISODE_ITEM["item"], "uniqueid": {"tvdb": "-1"}}}
    media = MediaResolver(_kodi(item=item, show=show)).resolve().media
    assert media is not None
    assert media.show_ids == {}
    assert media.episode_ids == {}


def test_unknown_uniqueid_keys_are_skipped_not_guessed():
    media = MediaResolver(_kodi()).resolve().media
    assert media is not None
    assert media.episode_ids == {}


def test_real_episode_ids_are_carried():
    item = {"item": {**EPISODE_ITEM["item"], "uniqueid": {"tvdb": "3110601", "unknown": "x"}}}
    media = MediaResolver(_kodi(item=item)).resolve().media
    assert media is not None
    assert media.episode_ids == {"tvdb": "3110601"}


def test_an_episode_id_equal_to_its_shows_is_dropped():
    """A scraper can store the series' id on its episode. Sent bare, it would be read as the
    episode's own id, so the receiver would look up a show as an episode."""
    item = {"item": {**EPISODE_ITEM["item"], "uniqueid": {"imdb": "tt1219024", "tvdb": "3110601"}}}
    media = MediaResolver(_kodi(item=item)).resolve().media
    assert media is not None
    assert media.episode_ids == {"tvdb": "3110601"}
    assert media.show_ids["imdb"] == "tt1219024"


def test_only_an_id_of_the_same_type_counts_as_a_duplicate():
    item = {"item": {**EPISODE_ITEM["item"], "uniqueid": {"tmdb": "83462"}}}
    media = MediaResolver(_kodi(item=item)).resolve().media
    assert media is not None
    assert media.episode_ids == {"tmdb": "83462"}


def test_credentials_in_the_playing_path_never_reach_the_model():
    item = {"item": {**EPISODE_ITEM["item"], "file": "smb://user:hunter2@nas/tv/S01E01.mkv"}}
    media = MediaResolver(_kodi(item=item)).resolve().media
    assert media is not None
    assert media.file == "smb://nas/tv/S01E01.mkv"
    assert "hunter2" not in (media.file or "")


def test_the_shows_own_year_is_read_with_its_ids():
    """Not the episode's year, which Kodi reports per episode and which changes per season."""
    show = {"tvshowdetails": {"uniqueid": {"tvdb": "83462"}, "year": 2008}}
    media = MediaResolver(_kodi(show=show)).resolve().media
    assert media is not None
    assert (media.year, media.show_year) == (2026, 2008)


def test_a_show_without_a_year_has_none():
    media = MediaResolver(_kodi()).resolve().media
    assert media is not None and media.show_year is None


def test_show_ids_are_fetched_once_per_show():
    kodi = _kodi()
    resolver = MediaResolver(kodi)
    resolver.resolve()
    resolver.resolve()
    assert len([c for c in kodi.calls if c[0] == "VideoLibrary.GetTVShowDetails"]) == 1


def test_a_show_with_no_ids_is_not_retried_every_episode():
    kodi = _kodi(show={"tvshowdetails": {"uniqueid": {}}})
    resolver = MediaResolver(kodi)
    resolver.resolve()
    resolver.resolve()
    assert len([c for c in kodi.calls if c[0] == "VideoLibrary.GetTVShowDetails"]) == 1


def test_forget_shows_clears_the_memo():
    kodi = _kodi()
    resolver = MediaResolver(kodi)
    resolver.resolve()
    resolver.forget_shows()
    resolver.resolve()
    assert len([c for c in kodi.calls if c[0] == "VideoLibrary.GetTVShowDetails"]) == 2


def test_resolves_a_movie_with_its_own_ids():
    item = {
        "item": {
            "id": 7,
            "type": "movie",
            "title": "Example film",
            "year": 2024,
            "file": "nfs://nas/movies/film.mkv",
            "uniqueid": {"tmdb": "999"},
        }
    }
    media = MediaResolver(_kodi(item=item)).resolve().media
    assert media is not None
    assert (media.media_type, media.library_id, media.season) == ("movie", 7, None)
    assert media.show_ids == {"tmdb": "999"}


def test_plexkodiconnect_playback_is_labelled_and_carries_the_rating_key():
    item = {
        "item": {
            "id": -1,
            "type": "episode",
            "title": "Example episode",
            "showtitle": "Show",
            "season": 1,
            "episode": 2,
            "year": 2026,
            "file": "plugin://plugin.video.plexkodiconnect/tvshows/3595/",
            "uniqueid": {},
        }
    }
    media = MediaResolver(_kodi(item=item, show={"tvshowdetails": {}})).resolve().media
    assert media is not None
    assert media.source == "plexkodiconnect"
    assert media.is_pkc is True
    assert media.plex_rating_key == "3595"


def test_local_playback_is_labelled_library():
    media = MediaResolver(_kodi()).resolve().media
    assert media is not None
    assert media.source == "library"
    assert media.is_pkc is False


def test_returns_none_when_nothing_is_playing():
    kodi = FakeKodi(rpc_handlers={"Player.GetActivePlayers": lambda params: {"result": []}})
    assert MediaResolver(kodi).resolve().media is None


def test_returns_none_for_a_media_type_we_do_not_report():
    item = {"item": {"id": 1, "type": "musicvideo", "title": "x", "file": "x"}}
    assert MediaResolver(_kodi(item=item)).resolve().media is None


def test_a_failing_show_lookup_still_yields_the_episode():
    def boom(params):
        raise RuntimeError("no show")

    media = MediaResolver(_kodi(extra={"VideoLibrary.GetTVShowDetails": boom})).resolve().media
    assert media is not None
    assert media.show_ids == {}
    assert media.season == 1


def _boom(params):
    raise RuntimeError("rpc down")


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({}, "ok"),
        ({"Player.GetActivePlayers": lambda params: {"result": []}}, "not_listed"),
        ({"Player.GetActivePlayers": lambda params: {"result": [{"playerid": 0, "type": "audio"}]}}, "not_listed"),
        ({"Player.GetItem": lambda params: {}}, "not_listed"),
        ({"Player.GetItem": _boom}, "error"),
        ({"Player.GetActivePlayers": _boom}, "error"),
        ({"Player.GetItem": lambda params: {"item": {"id": 3, "type": "channel"}}}, "not_library"),
        ({"Player.GetItem": lambda params: {"item": {"type": "unknown", "file": "/x.mkv"}}}, "not_library"),
        ({"Player.GetItem": lambda params: {"item": {"id": 1, "type": "musicvideo"}}}, "not_library"),
    ],
)
def test_resolution_reasons(extra, reason):
    resolution = MediaResolver(_kodi(extra=extra)).resolve()
    assert resolution.reason == reason
    assert (resolution.media is not None) is (reason == "ok")


def test_resolved_item_carries_its_play_count():
    item = {"item": {**EPISODE_ITEM["item"], "playcount": 3}}
    media = MediaResolver(_kodi(item=item)).resolve().media
    assert media is not None and media.playcount == 3
    kodi = _kodi()
    MediaResolver(kodi).resolve()
    asked = [params["properties"] for method, params in kodi.calls if method == "Player.GetItem"]
    assert asked and "playcount" in asked[0]


@pytest.fixture
def log_lines():
    logmod.reset()
    captured: list[str] = []
    logmod.configure(log_dir=None, debug=False, sink=lambda msg, level: captured.append(msg))
    yield captured
    logmod.reset()


def test_the_resolved_line_names_the_kinds_of_id_found_never_their_values(log_lines):
    item = {"item": {**EPISODE_ITEM["item"], "uniqueid": {"tvdb": "4711"}}}
    MediaResolver(_kodi(item=item)).resolve()
    [line] = [line for line in log_lines if "media.resolved" in line]
    assert "ids=imdb,tmdb,tvdb" in line and "episode_ids=tvdb" in line
    assert "4711" not in line and "83462" not in line


def test_an_episode_without_any_id_says_none(log_lines):
    item = {"item": {**EPISODE_ITEM["item"], "tvshowid": -1, "uniqueid": {}}}
    MediaResolver(_kodi(item=item)).resolve()
    [line] = [line for line in log_lines if "media.resolved" in line]
    assert "ids=none" in line and "episode_ids=none" in line
