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
  CrossWatch 0.15.0 or newer. See [Library sync](https://crosswatch-app.github.io/kodi-addon/library-sync/).

Tested on Kodi 21.3 (Omega) and the Kodi 22 (Piers) release candidate, with the Estuary,
Arctic Zephyr Mod and Arctic Zephyr Martian skins. Kodi on Android and other skins have not been tested yet. Library sync
has been tested on Kodi 21.3 so far.

![The Viewers window](docs/screenshots/viewers/viewers-split.png)

## Requirements

- Kodi 21 (Omega) or newer. Earlier versions are not supported. Tested on Kodi 21.3 and the
  Kodi 22 (Piers) release candidate.
- CrossWatch v0.13.3 or later, the first release with Kodi add-on support (marked
  experimental there). Rating needs v0.13.4 or later, and picking viewers from CrossWatch's
  user profiles needs v0.13.5 or later; Add viewer also lists the names in a route's username
  whitelist from v0.16.3. Library sync needs v0.15.0 or later.
- Kodi able to reach CrossWatch over the network, for example both on the same home network.
  CrossWatch does not need to reach Kodi, except for Link.
- For an `https://` address: a certificate from a public certificate authority. Self-signed
  certificates are not supported.

## Install

From the official Kodi add-on repository: in the add-on browser, choose "Install from
repository" > Kodi Add-on repository > Services > CrossWatch for Kodi > Install, then follow
the [Quick start](https://crosswatch-app.github.io/kodi-addon/quick-start/).

New releases reach the Rouzax Repository first, on the day they are published. See
[Install](https://crosswatch-app.github.io/kodi-addon/install/) for that and for zip installs.

## Documentation

The full documentation is at <https://crosswatch-app.github.io/kodi-addon/>.

- [Install](https://crosswatch-app.github.io/kodi-addon/install/): from the Kodi repository, the Rouzax Repository or a zip.
- [Quick start](https://crosswatch-app.github.io/kodi-addon/quick-start/): from install to playback reported per person.
- [Connect to CrossWatch](https://crosswatch-app.github.io/kodi-addon/connect/): pairing, Link, Unpair and manual setup.
- [Who watched](https://crosswatch-app.github.io/kodi-addon/who-watched/): how the add-on decides who watched.
- [Viewers](https://crosswatch-app.github.io/kodi-addon/viewers/): one viewer per person, with playlists or profiles.
- [Remembered answers](https://crosswatch-app.github.io/kodi-addon/remembered-answers/): the answers remembered per show.
- [Rating](https://crosswatch-app.github.io/kodi-addon/rating/): asking how it was after a watch.
- [Library sync](https://crosswatch-app.github.io/kodi-addon/library-sync/): keeping Kodi's library and each viewer's services in step.
- [Settings](https://crosswatch-app.github.io/kodi-addon/settings/): every setting and its default.
- [Troubleshooting](https://crosswatch-app.github.io/kodi-addon/troubleshooting/): problems by what you see.
- [What the add-on sends](https://crosswatch-app.github.io/kodi-addon/what-is-sent/): what goes to CrossWatch, and what happens in an outage.

## Getting help

Open an issue at [crosswatch-app/kodi-addon](https://github.com/crosswatch-app/kodi-addon/issues).
Questions are welcome in the [Kodi forum thread](https://forum.kodi.tv/showthread.php?tid=389119).

Developers: the payload contract is [docs/contract.md](docs/contract.md).

## Licence

GPL-2.0-only. See [LICENSE.txt](LICENSE.txt).

The status icons are Material Symbols by Google, under the Apache License 2.0
([resources/licences/apache-2.0.txt](resources/licences/apache-2.0.txt)).
