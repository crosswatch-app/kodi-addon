# CrossWatch for Kodi

Everyone in the household keeps their own watch history, in Kodi and on their own services.
This Kodi add-on connects Kodi to your own [CrossWatch](https://github.com/cenodude/CrossWatch), which keeps watch history,
ratings and progress in step between media servers and trackers, with a profile per person.
See the [CrossWatch wiki](https://wiki.crosswatch.app) for how CrossWatch itself is set up.

The add-on does two things:

- **Who watched what.** It reports what plays in Kodi, and who in the household is watching,
  so each person's history reaches their own Trakt, Simkl, Plex, Emby or Jellyfin account. A
  household sharing one Kodi profile does not end up sharing one watch history. Optionally,
  it asks for a rating after a watch.
- **Library sync** (optional). It keeps Kodi's library and each person's services in step,
  both ways: what someone watched, rated or stopped part-way on their services shows in Kodi
  for the items they own, and what you mark or rate in Kodi reaches their services. Needs
  CrossWatch 0.15.0 or newer. See [Library sync](library-sync.md).

## How it decides who watched

Kodi cannot tell who pressed play, so the add-on works it out, first match wins:

1. a smart playlist of a viewer contains the show or film;
2. the active Kodi profile belongs to a viewer;
3. otherwise Kodi asks when playback stops, and remembers the answer for a show.

With only one viewer, everything is credited to that viewer and nothing is asked. See
[Who watched](who-watched.md).

## How library sync works

CrossWatch never connects to Kodi, since Kodi boxes are not on all day; the add-on does the
talking whenever Kodi runs. One Kodi device per library is the sync device: it sends
CrossWatch each viewer's state of the items they own, and writes into Kodi what changed on
their services. Nothing is removed from Kodi or from a service unless you turn on "Send
removals made in Kodi". See [Library sync](library-sync.md).

!!! note "Tested on"

    Kodi 21.3 (Omega) and the Kodi 22 (Piers) release candidate, with the Estuary,
    Arctic Zephyr Mod and Arctic Zephyr Martian skins. Kodi on Android and other skins have not been tested yet. Library
    sync has been tested on Kodi 21.3 so far.

## Requirements

- Kodi 21 (Omega) or newer. Earlier versions are not supported. Tested on Kodi 21.3 and the
  Kodi 22 (Piers) release candidate.
- CrossWatch v0.13.3 or later, the first release with Kodi add-on support (marked
  experimental there). Rating needs v0.13.4 or later, and picking viewers from CrossWatch's
  user profiles needs v0.13.5 or later; Add viewer also lists the names in a route's username
  whitelist from v0.16.3. [Library sync](library-sync.md) needs v0.15.0 or later.
- Kodi able to reach CrossWatch over the network, for example both on the same home
  network. CrossWatch does not need to reach Kodi, except for Link.
- For an `https://` address: a certificate from a public certificate authority, such as
  Let's Encrypt through a reverse proxy. Self-signed certificates are not supported. Type the
  address with `https://`; without a scheme, `http://` is assumed.

Kodi's web server and JSON-RPC interface are not needed; only the optional
[Link](connect.md#link-shortcut) shortcut uses them.

## Where to go next

<div class="grid cards" markdown>

-   :lucide-download:{ .lg .middle } __Install__

    ---

    From the Kodi repository, the Rouzax Repository or a zip.

    [:octicons-arrow-right-24: Install](install.md)

-   :lucide-play:{ .lg .middle } __Quick start__

    ---

    The steps from an installed add-on to playback reported per person.

    [:octicons-arrow-right-24: Quick start](quick-start.md)

-   :lucide-link:{ .lg .middle } __Connect to CrossWatch__

    ---

    Pair the add-on with your CrossWatch.

    [:octicons-arrow-right-24: Connect to CrossWatch](connect.md)

-   :lucide-users:{ .lg .middle } __Who watched__

    ---

    How the add-on decides who watched something.

    [:octicons-arrow-right-24: Who watched](who-watched.md)

-   :lucide-refresh-cw:{ .lg .middle } __Library sync__

    ---

    Keep Kodi's library and each viewer's services in step.

    [:octicons-arrow-right-24: Library sync](library-sync.md)

-   :lucide-user-round-cog:{ .lg .middle } __Viewers__

    ---

    One viewer per person, recognised by playlist or profile.

    [:octicons-arrow-right-24: Viewers](viewers.md)

-   :lucide-history:{ .lg .middle } __Remembered answers__

    ---

    See, change or forget the answers remembered per show.

    [:octicons-arrow-right-24: Remembered answers](remembered-answers.md)

-   :lucide-star:{ .lg .middle } __Rating__

    ---

    Ask how it was after a watch, and send the score.

    [:octicons-arrow-right-24: Rating](rating.md)

-   :lucide-settings:{ .lg .middle } __Settings__

    ---

    Every setting, with its default.

    [:octicons-arrow-right-24: Settings](settings.md)

-   :lucide-life-buoy:{ .lg .middle } __Troubleshooting__

    ---

    Problems listed by what you see.

    [:octicons-arrow-right-24: Troubleshooting](troubleshooting.md)

-   :lucide-send:{ .lg .middle } __What the add-on sends__

    ---

    What goes to CrossWatch, and what happens during an outage.

    [:octicons-arrow-right-24: What the add-on sends](what-is-sent.md)

</div>
