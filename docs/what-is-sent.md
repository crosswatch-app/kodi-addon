# What the add-on sends

Everything goes to your own CrossWatch and nowhere else. CrossWatch then passes it on to the
services you set up there.

## What is sent

- **Playback**: start, pause, resume, progress and stop, for episodes and films.
- **A heartbeat** every five minutes, and straight away after pairing or a change of viewer
  names. It carries the names of all configured viewers, so CrossWatch can tell which of them
  have a route.
- **Ratings**, if you switched [rating](rating.md) on: the score per viewer, with the same item
  details as a stop, minus the file path and playback position.
- **Library sync**, if you set it up: each viewer's state of the items they own, and which of
  CrossWatch's changes were written into Kodi. See [With library sync](#with-library-sync).

Each playback event carries:

- who watched: the viewer names, and whether a playlist, a profile or the question decided it.
- the item: title, year, season, episode and episode title, and the ids Kodi has (such as TMDb,
  TVDb, IMDb).
- playback: duration, position and progress.
- the file path, with any user name and password removed, also from the share address inside
  an archive path (a `zip://` or `rar://` path to an archive on an `smb://` share). A query
  string (after `?`) that holds a `key=value` pair is replaced by `<redacted>`, together with
  anything after it, since a query string often carries an access token. So is a fragment
  (after `#`) that holds one, and so are request headers added after a `|` (such as a cookie
  or an authorization header). A `?` or `#` in a filename, with no `=` after it, is left as
  it is.
- this Kodi: its device name, the add-on's device id and the add-on version.
- for PlexKodiConnect playback, the Plex rating key. That playback is only reported when "Skip
  PlexKodiConnect playback" is off; it is on by default.

Only episodes and films with at least one real id (such as TMDb, TVDb or IMDb) are reported.
The ids can come from Kodi's library or from the add-on playing the item, see
[Episodes played by another add-on](#episodes-played-by-another-add-on). Music, live TV and
files Kodi knows nothing about are not reported.

The webhook token is sent in a request header, never in a URL.

Developers: the exact payload is the
[contract](https://github.com/crosswatch-app/kodi-addon/blob/main/docs/contract.md).

## Episodes played by another add-on

Some video add-ons play episodes that are not in Kodi's library. Several services need the
show's ids for an episode, and for these only the add-on playing it can tell them.

- **The add-on publishes the ids.** Many do, in the way the Trakt add-on asks for (the
  `script.trakt.ids` window property). They are then sent as the show's ids, and the episode
  reaches the same services as one from the library.
- **It does not.** The episode is reported with the ids the add-on put on it, if any. Services
  that need the show's ids refuse it. Only the add-on playing the episode can change that.

Nothing in Kodi says which video published ids belong to. CrossWatch for Kodi compares them with
the video and ignores ids that look left over from something played earlier, or from a video
that never started. Ids that were already there two minutes before the video started opening
count as left over too. It waits up to three seconds for the ids, so the start of such an
episode can be reported that much later.

If the add-on playing the episode also reports to one of your services itself, such as Trakt or
MDBList, turn that off in one of the two. Otherwise the same watch can appear there twice.

## With library sync

With [library sync](library-sync.md) set up, the add-on also sends, for each viewer, the items
that viewer owns:

- the item: title, year, season, episode and show, the ids Kodi has (and Kodi's own database
  id), the file path (cleaned as above) and when it was added to the library.
- that viewer's state: watched, play count and last played, rating, and resume point.
- items that left Kodi's library, marked as gone, so the services keep their history.
- the library's video sources: their folders (cleaned the same way) and names.

Items with no owner, and library items with a `plugin://` path, are never sent.

The heartbeat then also carries, per viewer, a random id and the viewer's name, whether sync
is on, Kodi's version and JSON-RPC version, and a fingerprint of Kodi's library: a hash of the database's location,
so devices sharing a library can be recognised. The location itself is not sent.

The add-on keeps its own record of what it synced in `sync.db` in the add-on's data folder, with
a few small files beside it (`sync_status.json` for the status screen among them). Titles are in
there, so it is as private as Kodi's own library.

## When CrossWatch cannot be reached

The add-on keeps trying each event for two minutes, then drops it. An old progress or pause
event is useless later and could even overwrite a newer resume point, so it is never sent late.
An answer that does not come from CrossWatch, such as a reverse proxy's login page, counts as
not reached. A saved watch survives it, even when the proxy answers with an error such as
`401` or `403`, and is tried again later.

**A finished watch is the exception.** When a stop completes a watch (played to the end, or
past Kodi's watched threshold, 90 percent by default), the add-on saves it to disk before
sending, so it survives CrossWatch being down and Kodi restarting. It is then:

- retried every five minutes while Kodi runs, and straight away when Kodi starts.
- delivered with its original time, marked as a late delivery. Plex, Emby and Jellyfin record
  the watch at the time it happened; Trakt, Simkl and CrossWatch's own history record it when
  it arrives.
- dropped, with a warning in the log, when CrossWatch itself refuses it, when it was saved more
  than seven days ago (checked when Kodi starts and before each retry, so a Kodi that keeps
  running drops it too), when more than 200 are waiting (the oldest goes), or when the token
  has changed since, for example by pairing with a different CrossWatch. A stored watch is never
  sent to a different CrossWatch.

Ratings are kept and retried the same way.

Kodi marks the item watched in its own library regardless. A dropped stop loses only who
watched it.

The saved watches are in `outbox.json` in the add-on's data folder,
`userdata/addon_data/service.crosswatch/` (in another Kodi profile:
`userdata/profiles/<profile>/addon_data/service.crosswatch/`). No other event is written to
disk.
