# AnyPS5 on Batocera

An unofficial add-on with two things: a converter that turns PlayStation 5 games into native Linux programs with
[AnyPS5](https://github.com/boykopovar/AnyPS5), and an artwork scraper for PS5 games. It adds PlayStation 5 to
EmulationStation. Everything lives in `/userdata`. Batocera's own files are not changed.

![The AnyPS5 converter](pictures/converter.png)

AnyPS5 is experimental, and most games do not run properly yet.

You need an x86_64 PC with AVX2 and Vulkan 1.3, Batocera 44 (43 may work), and games that are already
extracted and decrypted. No games, firmware or keys are included. With AMD or Intel graphics, AnyPS5 is faster when
Batocera has `/dev/udmabuf`; the installer says whether yours does.

**AnyPS5 does not work on Batocera 42 and older.** There you get only the scraper, as **PS5 Scraper**. After moving to
Batocera 43 or newer, **Update everything** (or an update from SBUA or BUA) adds AnyPS5.

**About `/dev/udmabuf`:** it is part of the Linux kernel, so this add-on cannot add it. Batocera 44 does not have it;
Batocera 45 butterfly does. Without it, AnyPS5 on AMD and Intel
graphics copies memory instead of sharing it, which is slower and can make some games draw wrongly. NVIDIA's own
driver does not use it.

**Want emulators too?** [PS5 on Batocera](https://github.com/rmach89/ps5bato) is the bigger version of this add-on. Install one
or the other: this installer stops when PS5 on Batocera is there.

## Install

Over SSH or in a terminal on Batocera:

    curl -L https://github.com/rmach89/anyps5bato/raw/refs/heads/main/install.sh | bash

This downloads AnyPS5 from its official releases and checks it against its checksum. The command is only needed once:
after that, **Update everything** in the converter updates the add-on and AnyPS5.

## The AnyPS5 converter

In EmulationStation, open **Ports > AnyPs5 Converter and Scraper**; it works with a controller. Or press F1, then
Applications > batocera.linux > AnyPS5 converter. **Settings > Show in EmulationStation** turns the Ports entry off or on.
Its menu:

| Choice | What it does |
|---|---|
| Convert a game folder | Converts a game for AnyPS5 |
| Convert games again | For games converted with an older AnyPS5 |
| Add updates and DLC | See *Game updates and DLC* |
| Unpack game files | Unpacks exFAT images and fake packages in `/userdata/roms/ps5` (see *exFAT images and fake packages*) |
| Unpack updates and DLC | The same, for the update and DLC folders |
| Get artwork and details for my games | Pictures, descriptions and dates (see below) |
| Show the last game log | The newest game log, and **Send to the developer** |
| Check this computer | What the PC has and lacks for PS5 games |
| Add PS5 artwork to my themes | See *Themes* |
| Update everything | The add-on and AnyPS5 (not shown when SBUA or BUA installed it) |
| Settings | Artwork sites and logins, combined picture style, window style, the entry in EmulationStation, stable or nightly AnyPS5, and going back to the previous AnyPS5 |

The version is under the logo, with **Update available** when there is something new.

## Play

1. In the AnyPS5 converter, choose **Convert a game folder** and pick the folder with `eboot.bin`. Games on the same
   drive are linked, so they take no extra space.
2. Close the file manager. The game is under PlayStation 5. A converted game is saved as `Title [ID] AnyPS5.ps5` and
   listed as "Title (AnyPS5)". You can rename it at the end of the conversion, or later in EmulationStation.

You can also right-click a game folder and choose **Convert PS5 game with AnyPS5**, in Batocera's file manager (F1) or
in Dolphin, under *Batocera*, with the KDE Plasma desktop from BUA or SBUA.

A game folder copied into `/userdata/roms/ps5` without converting it shows in the list too, so it can get artwork.
Starting it says that it has to be converted first.

Hold the button on a game > Advanced game options for AnyPS5's display, graphics and other options, and Batocera's own
power mode, battery mode (on handhelds), CPU cores, thermal profile, Ryzen TDP and video mode. Those apply only while the
game runs.

**How games start:** through Batocera's own launcher, like its built-in emulators, so its controller setup, screen and
power options, overlay and start/stop scripts apply. If that launcher cannot start a game, the add-on starts it itself.
`BATOCERA_LAUNCHER=no` in `anyps5.conf` always does the latter.

Dumps without PlayGo files (`sce_sys/playgo-chunk.dat` or `playgo-scenario.json`) are reported to AnyPS5 as fully
installed. Set `APS5_PLAYGO_UNLISTED_CHUNKS` in `anyps5.conf` to change that; other `ANYPS5_`, `APS5_` and `SDL_`
settings there are passed to every game too.

## With the KytyPS5 add-on

This add-on works beside the KytyPS5 add-on of BUA or SBUA, and never changes that one's files. Converted games start in
AnyPS5, and games that are not converted start in KytyPS5. The add-on puts one small system file of its own in
EmulationStation, because Batocera 44 ignores an emulator that no file lists, and sets each converted game to AnyPS5 in
`batocera.conf`. Uninstalling either add-on leaves the other working.

If you install KytyPS5 after this add-on, open the AnyPS5 converter once, or restart Batocera, so that converted games
start in AnyPS5 again. While KytyPS5 is installed, AnyPS5's own options are shown for a game once AnyPS5 is chosen as its
emulator.

## Updates

This is for an add-on installed directly; SBUA and BUA update theirs themselves (see *BUA and SBUA*).

The converter looks for updates each time it opens, and shows **Update available** under its version. **Update everything**
installs them and opens the converter again as the new version. If AnyPS5 changed, choose **Convert games again**
afterwards. At each boot the service also looks for a new official release of AnyPS5, and converts your games again when it
installs one. Turn that off with `AUTO_UPDATE=no` in `anyps5.conf`.

**Stable or nightly AnyPS5:** the default is the project's official releases. **Settings > Switch AnyPS5 between
stable and nightly** changes to builds of the newest source, made every night in the PS5 on Batocera repository. They have the
latest fixes but are untested, and show as *Nightly* with their date under the logo.

A release that needs a newer Batocera is skipped. **Settings > Go back to the previous AnyPS5** undoes an AnyPS5 update.

## Game updates and DLC

Put decrypted game updates in `/userdata/updates_dlc/ps5-content/update` and decrypted DLC in
`/userdata/updates_dlc/ps5-content/dlc`, one folder each, as dumped (with its `sce_sys/param.json`).
`/userdata/updates_dlc/ps5-content/info.txt` says the same. Then choose
**Add updates and DLC** in the converter. It lists what it found for your converted games, by their ID, and you tick
what to add.

- **Updates** are hard-linked over the game's files, so they take no extra space on the same drive. The files they
  replace are kept in the game's `.ps5bato-original` folder. The game is converted again afterwards.
- **DLC** is listed in the game's `anyps5-entitlements.ini`.
  AnyPS5 only checks that a DLC is owned, so DLC that adds new content may not work there.

exFAT images and fake packages can be unpacked first with **Unpack updates and DLC** (see *exFAT images and fake packages*).

## exFAT images and fake packages

A game kept as an exFAT disk image (`.exfat`) or a fake package (fPKG, `.pkg` or `.fpkg`) is unpacked into a normal game folder
that you can convert:

- **Games:** put the file in `/userdata/roms/ps5` and choose **Unpack game files**. Each one is unpacked there into
  a game folder named `Title [ID].ps5` and added to the game list. Then convert it. Afterwards you can delete the file, or keep it hidden
  in the list.
- **Updates and DLC:** put them in `/userdata/updates_dlc/ps5-content/update` or `.../dlc` and choose
  **Unpack updates and DLC**. Each one is unpacked into a folder beside it; then add them as above.

The game in an exFAT image has to be decrypted already. Retail packages from the PlayStation Store or a disc are encrypted
with the console's keys and cannot be unpacked. Unpacking needs free space for everything in the file. Compressed images
have to be decompressed first.

exFAT images are read by the add-on itself (`addon/exfat.py`), without mounting them or changing anything in them. For packages, the extractor, `ps5-pkg-extract`, uses SharpEmu's package
reader (GPL-2.0-or-later); its source and builds are in the
[PS5 on Batocera](https://github.com/rmach89/ps5bato) repository. The add-on downloads it, checked against GitHub's checksum, the first time it is needed.

## Themes

**Add PS5 artwork to my themes** makes PS5 pictures (logo, background, console and controller) for every place where a
theme has PS4 or older PlayStation artwork and none for PS5. It shows each picture with its theme and file, and puts in
only the ones you tick. Untick one to take it out again. No theme is touched until you choose, and a theme's own PS5
artwork is never replaced. What you chose is put back after a restart, because Batocera resets its own themes then.

![Choosing PS5 artwork for the themes](pictures/theme-artwork.png)

BUA's KytyPS5 add-on brings its own PS5 logo, so with that one you may not need a logo from here. Replace the `ps5-*`
files in `/userdata/system/add-ons/anyps5bato` to use other pictures.

## Controllers

The converter's windows work with a controller. Each button shows its PlayStation symbol: **Cross** goes ahead
(Open, OK, Save, Send), **Circle** cancels, **Square** closes, and **Triangle** does the window's other thing
(Check all, Send to the developer). The D-pad or the left stick moves, L1 and R1 go to the previous or next part of
a window, and Options ticks or unticks a box. The main menu's list is ready for the D-pad as soon as it opens, and
**Check all** opens its list again in the same place. The keyboard and mouse work as before.

## Sending a log

**Show the last game log** has **Send to the developer**. It asks what happened, then shows everything that will be
sent: the game logs, the conversion log and a description of the computer. Logins, network addresses and email
addresses are blanked first, because the log becomes a public issue on GitHub. It goes through a small relay to the
[PS5 on Batocera](https://github.com/rmach89/ps5bato) repository, so no GitHub account is needed.

A game that does not run in AnyPS5 cannot be fixed by this add-on: that is up to
[AnyPS5](https://github.com/boykopovar/AnyPS5) itself. Logs are for problems with the add-on: installing,
converting, starting games, artwork or the menus.

## Game artwork and details

Batocera's own scraper does not know PlayStation 5, so the AnyPS5 converter has one. **Get artwork and details for my
games** fetches screenshots, box art, logos, backgrounds, discs, descriptions, ratings and dates from eight sites:
ScreenScraper, LaunchBox, IGDB, TheGamesDB, SteamGridDB, RAWG, Giant Bomb and MobyGames. Each is asked for PS5 games
only (SteamGridDB, which is not sorted by console, by the exact name), and what one does not have is filled in from
the next. A game without a clear match is left alone; choose
it by itself to search for another name. The game's own pictures (its backgrounds and icon, in its `sce_sys` folder)
are offered too, as *From the game*, so a game no site knows yet still gets artwork. Disc pictures are saved as the
game's cartridge. Genres are also saved as EmulationStation's own genre numbers, so its genre filter finds the games.

Artwork is only fetched when you ask: the converter shows **N games without artwork** under its version when games
have none yet, and **Save and get artwork** at the end of a conversion opens the artwork window for that game.

**Kid mode:** each game is marked as a kid game, or not, from the age rating in its own details: rated 10 or younger
shows in EmulationStation's Kid mode, anything older does not. This happens when the converter opens and at each boot,
once per game, so changing a game's *Kidgame* in EmulationStation's metadata editor is kept.

You can pick the artwork yourself: for each game, a window shows every picture the sites have, with a preview and
where it comes from, so you can take the box front from one site and the box back from another. You choose for each
place EmulationStation can show: picture, box front, box back, 3D box, logo, fan art, title screen, disc, video and
manual (ScreenScraper has PDF manuals for a few games). The
artwork a game already has is listed first and stays unless you tick something else for its place. With several
games you can also let it pick automatically. (EmulationStation has no place for a spine.)
**Box in the game list**, under **Settings > Artwork sites and logins**, sets which box EmulationStation shows by
default: the box front (the default) or the 3D box when a site has one.

**Combined picture** puts the game's artwork into one picture with a PS5 in front, from a template: Playstation 5,
Playstation 5 Pro or Playstation 5 Slim. Choose the default under **Settings > Combined picture style**, which shows
each one's example, or None; a game's artwork window offers every template again. The background is the fan art (or a
screenshot), with the box (the 3D box when that is chosen), the logo and the disc in front. It is saved as the game's
`mix` picture and becomes the picture EmulationStation shows for it; choosing None for a game puts its own picture
back. Templates use Skraper's mix format; add your own as a folder with a `template.xml` and its pictures in
`/userdata/system/add-ons/anyps5bato/mix`.

| Site | What it needs, under **Settings > Artwork sites and logins** |
|---|---|
| ScreenScraper | Nothing: it works through the add-on's own developer ID. Your free ScreenScraper account (user name and password) is optional and gives you your own daily limit; a developer ID of your own can still be entered |
| LaunchBox | Nothing. Downloads its database (about 110 MB) at most every two weeks |
| IGDB | Nothing: it works through the add-on's own login. A client ID and secret of your own from https://dev.twitch.tv/console/apps are optional |
| TheGamesDB | Nothing: it works through the add-on's own key. A key of your own from TheGamesDB is optional and gives you your own monthly limit |
| SteamGridDB | A free API key: sign in at https://www.steamgriddb.com with Steam, then Preferences > API |
| RAWG | Nothing: it works through the add-on's own key. A free key of your own from https://rawg.io/apidocs is optional and gives you your own monthly limit |
| Giant Bomb | A free API key from https://www.giantbomb.com/api/ |
| MobyGames | A paid API key, from your profile at https://www.mobygames.com |

Logins are kept in `/userdata/system/add-ons/anyps5bato/scraper.conf`, which only root can read, and are sent only to the site
they belong to. The one exception: without a developer ID of your own, your ScreenScraper user name and password go to
ScreenScraper through the add-on's relay, which adds its developer ID and does not store them. Your ScreenScraper and IGDB logins from Batocera's own scraper settings are found and
used by themselves; one entered in the converter comes first. If ScreenScraper refuses your login, or its daily limit is
used up, the add-on carries on without it.

SteamGridDB is not sorted by console, so it is matched by the game's name alone; its covers, wide backgrounds and
logos are made by its community. Details and pictures from RAWG come from [rawg.io](https://rawg.io).

## Where things are

| What | Where |
|---|---|
| Add-on and converter | `/userdata/system/add-ons/anyps5bato` |
| Service that recreates the symlinks at boot, tidies new game folders and updates AnyPS5 | `/userdata/system/services/anyps5bato` |
| PS5 system and AnyPS5's options | `es_systems_anyps5.cfg` and `es_features_anyps5.cfg` in `/userdata/system/configs/emulationstation` (beside KytyPS5, `es_systems_ps5_anyps5.cfg`) |
| Games | `/userdata/roms/ps5` |
| Game updates and DLC to add | `/userdata/updates_dlc/ps5-content` |
| Saves | `/userdata/saves/ps5` |
| Entry in EmulationStation | `/userdata/roms/ports/AnyPs5 Converter and Scraper.sh` |
| Logs | `anyps5*.log` in `/userdata/system/logs` |
| Settings | `anyps5.conf` (add-on) and `scraper.conf` (artwork) in `/userdata/system/add-ons/anyps5bato` |
| Combined picture templates | `/userdata/system/add-ons/anyps5bato/mix` |

Games run as root on Batocera, with no sandbox. Only run games you trust.

## BUA and SBUA

**Installed from SBUA or BUA:** that menu then updates the add-on and AnyPS5. The converter's **Update everything**
and the updates at boot are off, and its note says **Update available in SBUA** (or BUA), so you know to update there.
They are on when the add-on is installed with the command above.
Running that command, or installing from the menu, switches between the two. After an update brings a newer AnyPS5, choose
**Convert games again** so your converted games use it.

`menu-entry/` holds ready entries for the add-on menus of
[BUA](https://github.com/batocera-unofficial-addons/batocera-unofficial-addons) and
[SBUA](https://github.com/KevoBato/sbua). Neither has been sent yet.

## Remove

    curl -L https://github.com/rmach89/anyps5bato/raw/refs/heads/main/install.sh | bash -s -- --uninstall

Games and saves are kept.

## For the repository

The code is shared with PS5 on Batocera. The *Sync* action merges what changed there (`tools/sync.py`) without what is about
its emulators, runs `tools/check.py`, and opens an issue instead of publishing when something needs a look.

## Licence

The add-on's own code is GPL-2.0-or-later. The installer downloads AnyPS5 and its `unwrap_self.py` (GPL-2.0-only) from
their own project; they run as separate programs. The combined picture templates are by rmach89. PlayStation and PS5 are
trademarks of Sony Interactive Entertainment, which has nothing to do with this project.
