# Troubleshooting

Problems listed by what you see. Several checks point at Kodi's log; [Logs](#logs) says where it
is and what the add-on writes there.

## Nothing arrives in CrossWatch

1. **Status line.** "Not paired" means the add-on has no connection: [pair](connect.md#pairing).
   "Paired with ..." only means CrossWatch answered at some point, so go on.
2. **Kodi's log.** `reporter.failed` means CrossWatch could not be reached: check that it runs
   and that Kodi can reach the paired address (the status line shows it).
   With `CERTIFICATE_VERIFY_FAILED` in it, the `https://` certificate is not trusted; it must come from a public authority such as Let's
   Encrypt. With `reason=not_crosswatch` in it, something answered at that address, but not
   CrossWatch's add-on endpoint. A reverse proxy's login page is one cause: let Kodi's requests
   to `/webhook/kodiwatcher` past the login, or pair with an address that reaches CrossWatch
   directly. With `status=404`, either CrossWatch is older than v0.13.3 and has no add-on
   endpoint (update it), or a [manual setup](connect.md#manual-setup-advanced) address has the
   wrong path (it must end in `/webhook/kodiwatcher`). Finished watches stay saved until then,
   for up to seven days. `reporter.rejected` with `status=401` means CrossWatch refused the
   token: pair again.
3. **The Kodi add-on in CrossWatch.** It must be switched on for this Kodi instance. Switching it
   off throws away this Kodi's token without any sign in Kodi; turn it back on and pair again.
4. **What you played.** Only episodes and films with a real id (TMDb, TVDb, IMDb and the like)
   are reported, and PlexKodiConnect playback is skipped by default. See
   [What the add-on sends](what-is-sent.md).
5. **An outage.** While CrossWatch was down, only finished watches were kept for later; the rest
   was dropped after two minutes. See
   [When CrossWatch cannot be reached](what-is-sent.md#when-crosswatch-cannot-be-reached).

Pairing again after a token change drops finished watches still waiting for delivery, because
they belong to the old token.

## Episodes from another add-on do not reach every service

The episode shows up in CrossWatch, but MDBList, PunchPlay or a Trakt rating fails, for example
with error 400 or `missing_ids`. These need the show's ids, and the episode came from a video
add-on instead of Kodi's library.

Look for the `media.resolved` line of that playback in the [log](#logs):

- `ids_from=plugin`: the show's ids were found and used. Look in CrossWatch for why the service
  refused them.
- `ids_from=item` or `ids_from=none`: no usable show ids were found. Usually the add-on playing
  the episode does not publish them; they can also have come later than three seconds after the
  start, or look like they belong to something played earlier. Ask that add-on's author to set
  the `script.trakt.ids` window property before playback starts, or play the episode from Kodi's
  library. See [What the add-on sends](what-is-sent.md#episodes-played-by-another-add-on).

## Playback arrives under nobody, or under the wrong person

- The viewer's name must match the name in that person's route "Username whitelist", or, for a
  route without a whitelist, the name of the user profile the route is assigned to (case and
  punctuation do not matter). A viewer showing "No CrossWatch route" is the giveaway; see
  [below](#a-viewer-shows-no-crosswatch-route).
- With two or more viewers, someone has to be named: by a playlist, a profile, or an answer to
  the question at the end. A skipped question sends the watch with no viewer.
- A playlist that changes with playback, such as "Continue Watching", credits whoever owns it;
  see [Smart playlists](who-watched.md#smart-playlists).
- A playlist wins over a remembered answer. In [Remembered answers](remembered-answers.md), a
  show marked "Covered by" is decided by that playlist, so fix the playlist rather than the
  answer.

## The who-watched question never appears

It is skipped on purpose in several cases, such as a single viewer, playback stopped in the
first three minutes, or autoplay moving on to the next episode. See the list under
[The question at the end](who-watched.md#the-question-at-the-end).

It is also not asked for a show with a remembered answer; check
[Remembered answers](remembered-answers.md).

## A viewer shows "No CrossWatch route"

No route in CrossWatch accepts this viewer's name, so their playback goes nowhere. Check:

1. that the person has a Kodi watcher route in CrossWatch at all.
2. that the route's "Username whitelist" holds the viewer's name. Case and punctuation do not
   matter; anything else does. A route without a whitelist takes the name of the user profile
   it is assigned to instead, and nobody else.
3. if you just renamed the viewer, that the whitelist has the new name.

The line updates at the add-on's next check-in, within five minutes (at once after adding or
renaming a viewer).

## A person is missing from Add viewer

"Add viewer" lists CrossWatch user profiles that are assigned to a route on this Kodi without a
username whitelist and, with CrossWatch v0.16.3 or newer, the names in the whitelists of this
Kodi's routes. It leaves out people who are already viewers. Check:

1. that the person's Kodi watcher route in CrossWatch is assigned to their user profile, on the
   Kodi instance this add-on is paired with, and that its "Username whitelist" is empty. A
   route with a whitelist takes the names in it instead: with an older CrossWatch, type the
   viewer's name to match the whitelist.
2. that no viewer is linked to them already; a viewer that shows "Name from CrossWatch" is.
3. that the add-on has checked in since the route changed: within five minutes. Close the
   Viewers window and open it again.

CrossWatch releases before v0.13.5 list no people, so "Add viewer" always opens the keyboard
there.
To add someone without a profile, select "Type a name".

## A typed name is refused as the same as another

"CrossWatch treats this name as the same as `<name>`" means CrossWatch ignores case, spaces and
punctuation when it compares names, so it could not tell the two viewers apart and would send
both their playback to the same routes. Choose a name that differs in a letter or digit (an
accent counts).

Only two people picked from CrossWatch's list may differ just in spaces or punctuation, because
CrossWatch keeps two profiles like that apart. If both people have profiles, pick them instead
of typing.

## A playlist or profile shows as missing

The playlist or Kodi profile was renamed or deleted. Open that viewer's "Playlists" or
"Profiles", untick the entry tagged "missing", tick the right one and press Done. While a
playlist is missing, none of that viewer's playlists count.

## A playlist shows as unusable

The playlist is not a playlist of TV shows or films, so it never credits anyone. It does not
appear in the picker, so there is nothing to untick: open that viewer's "Playlists" and press
Done to remove it. Or change the playlist's type to TV shows or Movies in Kodi.

If Kodi has no TV show or film smart playlists at all, the picker does not open. Make one in
Kodi first, then close the Viewers window and open it again.

## No rating question appears

"Ask for a rating" is Off by default. If it is on, see [When it asks](rating.md#when-it-asks)
for the cases where it is skipped.

## Ratings do not arrive

Look in Kodi's log for:

| Log line | Meaning |
|---|---|
| `reporter.rejected` with `reason=unsupported_event` | Your CrossWatch is too old for ratings. Update it. |
| `reporter.rejected` with `reason=no_rating_target` | None of the matching routes takes this kind of rating, for example an episode rating for Simkl. See [Where ratings go](rating.md#where-ratings-go). |
| `reporter.rejected` with `reason=no_matching_route` | No route accepts the viewer; see [No CrossWatch route](#a-viewer-shows-no-crosswatch-route). |
| `reporter.rated` with `failed=` above 0 | A service refused the rating. CrossWatch's log has the reason. |

## Library sync

Open **Library sync status** in the add-on settings (Library sync category) and find what it
shows below. See [Library sync](library-sync.md) for how sync works.

### Library sync is off

Set up library sync was not run since pairing with this CrossWatch, or library sync was
stopped on this device. Run Set up library sync.

### Waiting: something is playing

Sync waits while something plays and for a minute after. Nothing to do.

### Waiting: Kodi is updating the library

Sync waits during a library scan or clean, and runs a full sync afterwards. Nothing to do.

### Waiting: reading the viewers' playlists

The add-on is working out who owns what. If it stays, a playlist cannot be read: the "Needs you"
list names it. Fix that playlist in Kodi or in the viewer's playlists (see
[A playlist shows as unusable](#a-playlist-shows-as-unusable)).

### Waiting for CrossWatch

One of these:

- CrossWatch has not answered yet, or answered with an error and the add-on tries again with
  growing pauses. Check that CrossWatch runs and that Kodi can reach it; Kodi's log has the
  reason (see [Logs](#logs)).
- CrossWatch is older than 0.15.0. Update it.
- Another device syncs this library: see the next entry.
- It also shows for a while after a full sync, while CrossWatch syncs with your services.
  Until the first sync round has settled (and, if you chose to send existing ratings, until
  they have been sent), it also shows for up to five minutes after a change made in Kodi.

### Another device syncs this library

Only one Kodi device per library syncs, and another one was first. Either leave it that way
(this device keeps reporting playback), or use "Stop library sync on this device" on the other
device. If the other device is paired with a different CrossWatch connection, this one
then takes over by itself.

### Paused: another device syncs this library

Another device paired with this same connection is the sync device, so this one stopped
asking. To move sync here, use "Stop library sync on this device" on the other device, then run
Set up library sync on this one.

### Waiting: CrossWatch syncs none of this Kodi's viewers

CrossWatch answers, but none of this Kodi's viewers has a sync there, so nothing goes up or
comes down. One of these:

- This Kodi has several viewers, and none is linked in CrossWatch yet. Link them in
  CrossWatch's Kodi panel (see
  [Link each viewer in CrossWatch](library-sync.md#link-each-viewer-in-crosswatch)).
- CrossWatch also reaches this Kodi by its address (Kodi's web server, JSON-RPC). CrossWatch
  then syncs that Kodi itself and leaves the add-on out. In CrossWatch 0.16.4 or later, choose
  "Turn off JSON-RPC" in CrossWatch's Kodi settings, next to "Library sync uses JSON-RPC while
  it is connected". The add-on, its pairing and the Watcher routes stay; sync pairs on that
  profile move to the add-on. CrossWatch refuses while a route sends scrobbles to this Kodi,
  because that still needs JSON-RPC.

The line goes away at the next heartbeat after the fix, within five minutes.

### Stopped on this device

Library sync was stopped with "Stop library sync on this device". Run Set up library sync to
start again.

### Paused: this device's id changed

The add-on's device id changed (Settings, CrossWatch category, "Device id"), and CrossWatch still
has the old one as the sync device. Set the old id back, then run Set up library sync. To keep
the new id, pair again (that frees the sync device in CrossWatch), then run Set up library
sync.

### Stopped: CrossWatch refused this device's token

CrossWatch no longer accepts this Kodi, for example because the Kodi add-on was switched off for
it in CrossWatch. Pair again (see [Pairing](connect.md#pairing)), then run Set up library sync.

### Stopped: the paired CrossWatch has no library sync

CrossWatch answered that it has no library sync: it is older than library sync, or the paired
address has the wrong path (it must end in `/webhook/kodiwatcher`). Update CrossWatch or pair
again, then restart Kodi.

### Stopped: the sync record is missing or unreadable

The add-on's own record of what it synced (`sync.db` in the add-on's data folder) is gone,
damaged, or from another version of the add-on. Run Set up library sync. A damaged record is
kept as `sync.db.bad` and replaced by a new one; each viewer starts over at CrossWatch, which
removes nothing from your services. The new record is filled from Kodi's history, as at the
first Start.

### This device has no id

Leave "Device id" blank in the add-on settings to have one made, or set one. It takes effect at
once.

### `<name>` has no sync user in CrossWatch

CrossWatch has no library sync set up for that viewer. In CrossWatch's Kodi panel, Library
sync card, pick a service for that viewer and press Set up sync (see
[Link each viewer in CrossWatch](library-sync.md#link-each-viewer-in-crosswatch)).

### CrossWatch refused `<name>`'s library as too large

Uploads for that viewer stopped: even split into small parts, CrossWatch or a reverse proxy in
front of it refused them, or the library has more than 250,000 items for one viewer. Raise the
proxy's request size limit, then restart Kodi; Kodi's log shows the refusal.

### CrossWatch refused `<name>`'s changes, or was busy with them

A refusal is logged by CrossWatch, with the reason. A busy CrossWatch is tried again later by
itself.

### Syncing `<name>` hit a problem

Something failed on the way, for example the network or a certificate, and the add-on tries
again by itself. The code in brackets says what; `sync.upload.failed` in Kodi's log has the
details of a failed upload. When nothing has got through for over an hour, Kodi also shows a
notification, "CrossWatch library sync: Failing for an hour. See its status.", once per Kodi
start, after a new attempt failed while nothing was playing.

With `not_crosswatch`, something other than CrossWatch answered, such as a reverse proxy or a
firewall in front of it. If it never clears while playback still reaches CrossWatch, see
[A firewall refuses the library upload](#a-firewall-refuses-the-library-upload).

### A firewall refuses the library upload

When library sync first starts, and at least once a day after that, the add-on sends each
viewer's whole library to CrossWatch in one compressed request: every film and episode with
its ids and watched state. For a library of a thousand episodes that is tens of thousands of
values. A web application firewall in front of CrossWatch can limit how many values one
request may hold and refuse a larger one before CrossWatch sees it. Playback reports and small
sync changes are well under such limits, so they still get through.

What you see:

- The library sync status shows "Syncing `<name>` hit a problem (not_crosswatch); it tries
  again." and it never clears.
- Kodi's log shows `sync.upload.failed` with `kind=full`, `status=403` and
  `error=not_crosswatch`; `rows=` and `bytes=` say how large the refused request was.
- The reverse proxy's access log shows `POST` requests to
  `/webhook/kodiwatcher/sync/v1/upload` answered with `403`, about every 15 minutes per
  viewer.

The fix is to exempt that one address from the firewall's limit on the number of values,
rather than raising the limit for every site: checking a request takes longer the more values
it holds. What the exemption gives up: values over the limit reach CrossWatch without the
firewall's rules looking at them. CrossWatch checks the add-on's token before it reads the
request.

**CrowdSec AppSec.** CrowdSec AppSec unpacks the compressed request, allows 1000 values by
default, and logs `protocol error: too_many_args` when it refuses one. Add an AppSec
configuration with this hook, replacing `crosswatch.example.com` with the host name Kodi uses
for CrossWatch (and the path, if CrossWatch sits under a sub-path):

```yaml
pre_eval:
  - filter: req.Host == "crosswatch.example.com" && req.Method == "POST" && req.URL.Path == "/webhook/kodiwatcher/sync/v1/upload"
    apply:
      - AllowProtocolError(ProtocolErrorTooManyArgs)
```

List the configuration under `appsec_configs` in CrowdSec's AppSec acquisition file, then
restart CrowdSec. The next upload goes through without any step in Kodi. Tested with CrowdSec
1.8.3.

### `<name>`'s first sync came more than a day after setup

That viewer was there at the first Start, but their first full sync began more than a day later
(for example Kodi was off in between). Kodi's history was not sent
for them, because by then it may hold other people's plays. Their services fill it in.

### Marks were dropped

Watched marks waiting to go up were dropped: more than 10,000 were waiting, they were older
than 30 days, or the item had since been replaced in Kodi. Make them again if they matter.

### The paired address changed

The add-on was paired with another address or CrossWatch since Set up library sync last ran.
Run it again to sync with the new one.

### The counts look wrong

They come from the playlists, the profiles, the remembered answers and the viewers, as of the
last full sync. Check the viewers' playlists first. An item with the wrong owner gets the wrong
person's history, so correct it before running Set up library sync.

## The add-on stopped reporting after an update

If Kodi updated or stopped the add-on while a "Who watched it?" or rating question was on
screen, Kodi stops it forcefully, and it does not start again until Kodi restarts. Restart
Kodi. If Kodi was shutting down at that moment, it can hang while closing; close it fully
and start it again. This comes from how Kodi stops add-ons
([#60](https://github.com/crosswatch-app/kodi-addon/issues/60)).

## Logs

Failures and refusals, such as `reporter.failed` and `reporter.rejected`, always go to Kodi's
log, `kodi.log`. The add-on's routine lines, such as check-ins and each event it sends, appear
there only with Kodi's own debug logging on (Settings > System > Logging > "Enable debug
logging"), as Kodi's add-on rules ask. The [Kodi wiki](https://kodi.wiki/view/Log_file) says
where to find the log.

For more detail, switch on "Enable debug logging" in the [Advanced settings](settings.md#advanced).
The add-on then also writes `crosswatch.log` in the `logs` folder of its data folder,
`userdata/addon_data/service.crosswatch/logs/` (in another Kodi profile, under
`userdata/profiles/<profile>/`; the [Kodi wiki](https://kodi.wiki/view/Userdata) says where
`userdata` is). It is capped at 500 KB plus three older files, with times in UTC. Switch it off
again when you are done, because it records titles and viewer names.

What the logs never contain: the webhook token, pairing codes and the address of your
CrossWatch; Settings shows which address is paired. The normal lines in `kodi.log`
carry no titles or viewer names either. One exception outside the add-on's control: with
Kodi's own debug logging on, `kodi.log` records the one-time code that a [Link](connect.md#link-shortcut)
hands over. It is used up by then.

## Getting help

Open an issue at [crosswatch-app/kodi-addon](https://github.com/crosswatch-app/kodi-addon/issues).
Attach `kodi.log`, and `crosswatch.log` if you have one, but check them for anything you would
rather not share first.

Questions are welcome in the [Kodi forum thread](https://forum.kodi.tv/showthread.php?tid=389119);
bug reports go to GitHub.
