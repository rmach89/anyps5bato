#!/usr/bin/env python3
# AnyPS5 add-on for Batocera (personal, unofficial).
# SPDX-License-Identifier: GPL-2.0-or-later
"""Converts decrypted PS5 game folders with AnyPS5 and launches the results.

anyps5.py convert <game folder>    convert into /userdata/roms/ps5
anyps5.py reconvert <game.ps5>     convert an existing game again, keeping its saves
anyps5.py launch -rom <game.ps5>   start a game (called by EmulationStation)
anyps5.py stop                     stop the running game (called by the exit hotkey)
anyps5.py setup [--update]         download the AnyPS5 converter and libraries
anyps5.py link | unlink | status   manage the system symlinks (called by the service)
anyps5.py artwork [--remove]       put the PS5 artwork chosen in the converter in the themes again
anyps5.py menu [--remove]          the converter's entry under Ports in EmulationStation
anyps5.py scrape [game ...]         get artwork and details for PS5 games
anyps5.py tidy [--remove]          show game folders that were copied in as one game each
anyps5.py rollback                 go back to the AnyPS5 version used before the last update
anyps5.py check                    check this machine against AnyPS5's requirements
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import emulators  # noqa: E402
import content  # noqa: E402
import exfat  # noqa: E402
import mix  # noqa: E402
import power  # noqa: E402
import scraper  # noqa: E402

USERDATA = Path(os.environ.get("ANYPS5_USERDATA", "/userdata"))
ROOT = Path(os.environ.get("ANYPS5_ROOT", "/"))
HOME = USERDATA / "system/add-ons/anyps5bato"
# PS5 on Batocera, which has all of this and more: when it is installed too, this add-on leaves everything to it
BIGGER = USERDATA / "system/add-ons/ps5/anyps5.py"
# the KytyPS5 add-on of SBUA and BUA, which plays the games that are not converted when it is installed
KYTY = USERDATA / "system/add-ons/kytyps5/kyty_emulator"
RUNTIME = HOME / "runtime"
PREVIOUS = HOME / "runtime.previous"
SKIPPED = HOME / "skipped-version"
ART_CACHE = HOME / "artwork"
CONF = HOME / "anyps5.conf"
ROMS = USERDATA / "roms/ps5"
SAVES = USERDATA / "saves/ps5"
LOGS = USERDATA / "system/logs"
BATOCERA_CONF = USERDATA / "system/batocera.conf"
ES_CONFIG = USERDATA / "system/configs/emulationstation"
RUN = Path(os.environ.get("ANYPS5_RUN", "/var/run/anyps5.json"))
TMP = Path("/tmp")

REPO = "boykopovar/AnyPS5"
# this add-on's own repository
ADDON_REPO = "rmach89/anyps5bato"
# builds of the newest AnyPS5 source, made every night, and the PKG extractor; both are published there
NIGHTLY_REPO = "rmach89/ps5bato"
NIGHTLY = re.compile(r"v[0-9.]+-nightly\.(\d{12})\.[0-9a-f]{10}")
LATEST_API = "https://api.github.com/repos/{}/releases/latest"
PINNED = "v0.1.6"
PINNED_SHA256 = {
    "relinker-v0.1.6": "9b5d70dd79bd8fb918a4c640adc63c84cb7469c0df63dceee2bf280ab208163d",
    "prx-linux-v0.1.6.tar.gz": "f0bdc9bfcddb650d28a579b87ba138a7dbb75762450f27d64da000c15900cbee",
}
# AnyPS5's tool that unpacks eboot.bin. It is GPL-2.0-only, so it is fetched from AnyPS5 instead of included here.
UNWRAP_URL = f"https://raw.githubusercontent.com/{REPO}/{PINNED}/tools/unwrap_self.py"
UNWRAP_SHA256 = "b12266dcd1907ab2e4b441ffa0a231d64045c8a7ce0bb2b5e0c61d46819420d5"

MODULE_DIRS = ("sce_module", "sce_modules", "prx")
EXTRA_MODULE_DIRS = ("Media/Modules", "Media/Plugins")
GUEST_SUFFIX = ".guest.prx"
ELF_MAGIC = b"\x7fELF"
SELF_MAGICS = (b"\x4f\x15\x3d\x1d", b"\x54\x14\xf5\xee")
PKG_MAGICS = (b"\x7fCNT", b"\x7fFIH")
CPU_FLAGS = ("avx2", "fma", "f16c", "bmi1", "bmi2", "movbe", "abm")
# written by the game beside app.elf; kept in /userdata/saves/ps5
SAVE_DIRS = ("_sd", "_trophy")

# system path -> file in the add-on folder; / is rebuilt at every boot, so the service recreates these
LINKS = {
    "usr/bin/anyps5-converter": "anyps5-converter",
    "usr/share/applications/anyps5-converter.desktop": "anyps5-converter.desktop",
    "usr/share/icons/batocera/anyps5.png": "anyps5.png",
    "usr/share/file-manager/actions/ps5.anyps5.convert.desktop": "ps5.anyps5.convert.desktop",
}
CONVERT_LINK = "usr/share/file-manager/actions/ps5.anyps5.convert.desktop"

# AnyPS5 does not work on older Batocera; there only the artwork scraper is offered
ANYPS5_MIN_BATOCERA = 43


def batocera_major():
    """Batocera's main version number, such as 44, or None if it cannot be read."""
    try:
        text = (ROOT / "usr/share/batocera/batocera.version").read_text()
    except OSError:
        return None
    found = re.match(r"\s*(\d+)", text)
    return int(found.group(1)) if found else None


def anyps5_supported():
    major = batocera_major()
    return major is None or major >= ANYPS5_MIN_BATOCERA


def app_name():
    """The converter's name: PS5 Scraper where AnyPS5 does not work, since there it only scrapes."""
    return "AnyPS5 converter" if anyps5_supported() else "PS5 Scraper"


def app_icon():
    """The converter's icon: the PS5 Scraper one where AnyPS5 does not work, since there it only scrapes."""
    return "anyps5.png" if anyps5_supported() else "ps5-scraper.png"


def links():
    """LINKS, without the right-click convert where AnyPS5 does not work, and with that Batocera's icon."""
    chosen = {path: name for path, name in LINKS.items() if anyps5_supported() or path != CONVERT_LINK}
    chosen["usr/share/icons/batocera/anyps5.png"] = app_icon()
    chosen["usr/share/applications/anyps5-converter.desktop"] = ("anyps5-converter.desktop" if anyps5_supported()
                                                                 else "ps5-scraper.desktop")
    return chosen


class AddonError(Exception):
    """A problem to show to the user as is."""


class Cancelled(Exception):
    pass


class Report:
    """Progress sink: prints on a terminal, and the GUI replaces it."""

    def message(self, text):
        print(text, flush=True)

    def percent(self, value):
        pass

    def check(self):
        """Raises Cancelled when the user gave up."""


# ------------------------------------------------------------------ settings

def read_conf():
    values = {}
    if CONF.is_file():
        for line in CONF.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def set_conf(key, value):
    lines = CONF.read_text(encoding="utf-8").splitlines() if CONF.is_file() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() != key]
    temporary = CONF.with_suffix(".new")
    temporary.write_text("\n".join([*kept, f"{key}={value}"]) + "\n", encoding="utf-8")
    os.replace(temporary, CONF)


def channel():
    return "nightly" if read_conf().get("ANYPS5_CHANNEL", "").lower() == "nightly" else "stable"


def cpu_info():
    vendor, flags = "", set()
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "vendor_id" and not vendor:
            vendor = value.strip()
        elif key.strip() == "flags" and not flags:
            flags = set(value.split())
    return vendor, flags


def needs_intel():
    choice = read_conf().get("TO_INTEL", "auto").lower()
    if choice in ("1", "yes", "on", "true"):
        return True
    if choice in ("0", "no", "off", "false"):
        return False
    return cpu_info()[0] != "AuthenticAMD"


def runtime_version():
    try:
        return (RUNTIME / "VERSION").read_text().strip()
    except OSError:
        return ""


@contextlib.contextmanager
def in_use(exclusive=False):
    """Games hold this while they run, so an update never swaps the libraries under one."""
    with open(HOME / ".lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield


def require_batocera():
    if not anyps5_supported():
        raise AddonError(f"AnyPS5 does not work on Batocera {batocera_major()}: it needs Batocera "
                         f"{ANYPS5_MIN_BATOCERA} or newer.")


def require_runtime():
    require_batocera()
    if not (HOME / "unwrap_self.py").is_file() or not (RUNTIME / "relinker").is_file() or not (RUNTIME / "libs/libkernel.prx").is_file():
        raise AddonError("AnyPS5 itself is not installed yet. "
                         "Install the add-on again while online.")


# ---------------------------------------------------------------- game folder

def magic(path):
    try:
        with open(path, "rb") as file:
            return file.read(4)
    except OSError:
        return b""


def find_game(folder):
    """Returns the folder that holds the game's executable, and the executable."""
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise AddonError(f"Not a folder: {folder}")
    if (folder / "app0").is_dir() and not (folder / "eboot.bin").is_file():
        folder = folder / "app0"
    candidates = [folder]
    for _ in range(3):
        hits = [c for c in candidates if (c / "eboot.bin").is_file()]
        if len(hits) == 1:
            return hits[0], hits[0] / "eboot.bin"
        if hits:
            names = "\n".join(f"  {h}" for h in hits)
            raise AddonError(f"There is more than one game in this folder. Choose one of them:\n{names}")
        following = []
        for candidate in candidates:
            try:
                following += [c for c in sorted(candidate.iterdir())
                              if c.is_dir() and not c.is_symlink() and not c.name.startswith(".")]
            except OSError:
                pass
        candidates = following[:500]
    elves = [p for p in sorted(folder.glob("*.elf")) if magic(p) == ELF_MAGIC]
    if len(elves) == 1:
        return folder, elves[0]
    if any(magic(p) in PKG_MAGICS for p in folder.glob("*.pkg")):
        raise AddonError("This folder holds a .pkg file. AnyPS5 cannot open packages: it needs a game "
                         "that is already extracted and decrypted, with its eboot.bin.")
    raise AddonError(f"No eboot.bin found in {folder}.\n"
                     "Choose the folder of an extracted, decrypted PS5 game.")


def read_metadata(game, fallback):
    title, title_id = "", ""
    try:
        data = json.loads((game / "sce_sys/param.json").read_text(encoding="utf-8-sig"))
        title_id = data.get("titleId") or ""
        localized = data.get("localizedParameters") or {}
        language = localized.get("defaultLanguage") or data.get("defaultLanguage")
        entries = [localized.get(language), localized.get("en-US")] + list(localized.values())
        title = next((e["titleName"] for e in entries if isinstance(e, dict) and e.get("titleName")), "")
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    title = title if isinstance(title, str) else ""
    title_id = title_id if isinstance(title_id, str) else ""
    return " ".join(title.split()) or fallback, re.sub(r"[^A-Za-z0-9_-]", "", title_id)


CONVERTED_SUFFIX = " AnyPS5.ps5"
# what converted games were called for a short while
DOTTED_SUFFIX = ".anyps5.ps5"
NAMING = 3


def safe_name(title, title_id, suffix=".ps5"):
    name = re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|]', " ", title)
    name = " ".join(name.split()).strip(". ")
    while len(name.encode()) > 150:
        name = name[:-1]
    name = name.strip(". ") or "PS5 game"
    return f"{name} [{title_id}]{suffix}" if title_id else f"{name}{suffix}"


# ----------------------------------------------------------------- conversion

def run_logged(command, log, report, cwd=None):
    """Runs a tool, sends its output to the log and the report, and returns (code, last lines)."""
    log.write("$ " + " ".join(map(str, command)) + "\n")
    log.flush()
    tail = []
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen([str(c) for c in command], stdout=output, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, cwd=cwd)
        try:
            while True:
                try:
                    process.wait(0.3)
                    break
                except subprocess.TimeoutExpired:
                    report.check()
        except BaseException:
            process.kill()
            process.wait()
            raise
        output.seek(0)
        for raw in output:
            line = raw.decode(errors="replace").rstrip().split("\r")[-1]
            log.write(line + "\n")
            if line.strip():
                tail = (tail + [line.strip()])[-6:]
    log.flush()
    return process.returncode, tail


def unwrap(source, target, log, report):
    """Turns a decrypted SELF into the plain ELF the converter reads."""
    code, tail = run_logged([sys.executable, "-I", HOME / "unwrap_self.py", source, target], log, report)
    return code == 0 and target.is_file(), tail


def stage_inputs(game, executable, staging, log, report):
    """Copies the code files into a clean folder, unwrapping SELF containers."""
    report.message("Preparing the game's executable and modules")
    main = staging / executable.name
    kind = magic(executable)
    if kind == ELF_MAGIC:
        shutil.copyfile(executable, main)
    elif kind in SELF_MAGICS:
        done, tail = unwrap(executable, main, log, report)
        if not done:
            raise AddonError(f"{executable.name} could not be unpacked. It is probably still encrypted, "
                             "and AnyPS5 needs a decrypted game.\n\n" + "\n".join(tail[-2:]))
    else:
        raise AddonError(f"{executable.name} is not a decrypted PS5 executable.")

    arguments, warnings, standard = [], [], False
    for name in MODULE_DIRS + EXTRA_MODULE_DIRS:
        directory = game / name
        if not directory.is_dir():
            continue
        target = staging / name
        target.mkdir(parents=True)
        count = 0
        for module in sorted(directory.iterdir()):
            report.check()
            if not module.is_file() or module.name.endswith(GUEST_SUFFIX):
                continue
            kind = magic(module)
            if kind == ELF_MAGIC:
                shutil.copyfile(module, target / module.name)
                count += 1
            elif kind in SELF_MAGICS:
                done, _ = unwrap(module, target / module.name, log, report)
                if done:
                    count += 1
                else:
                    warnings.append(f"{name}/{module.name} is encrypted or damaged and was left out")
        if name in MODULE_DIRS:
            standard = True
        elif count:
            arguments += ["--module-dir", name]
    if not standard:
        (staging / "sce_module").mkdir()
    patches = game / "relinker-patches.toml"
    if patches.is_file():
        shutil.copyfile(patches, staging / patches.name)
    return main, arguments, warnings


def list_resources(game):
    """Every file of the game except the converter's own output: [(relative path, size)]."""
    files, root = [], game.resolve()
    for directory, names, filenames in os.walk(game):
        names.sort()
        for filename in filenames:
            path = Path(directory, filename)
            if filename.endswith(GUEST_SUFFIX) or content.ORIGINALS in path.relative_to(game).parts:
                continue
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                continue
            if path.is_file():
                files.append((path.relative_to(game), path.stat().st_size))
    return files


def can_hardlink(source, directory):
    probe = directory / ".link-test"
    try:
        os.link(source, probe)
    except OSError:
        return False
    probe.unlink()
    return True


def copy_resources(game, app0, report):
    files = list_resources(game)
    total = sum(size for _, size in files)
    linked = can_hardlink(game / files[0][0], app0)
    if linked:
        report.message("Adding the game's files (no extra disk space needed)")
    else:
        free = shutil.disk_usage(app0).free
        if free < total + 512 * 1024 * 1024:
            raise AddonError(f"Not enough free space: the game needs {total / 1e9:.1f} GB "
                             f"and only {free / 1e9:.1f} GB is free.")
        report.message(f"Copying the game's files ({total / 1e9:.1f} GB)")
    done = 0
    for relative, size in files:
        report.check()
        target = app0 / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if linked:
            try:
                os.link((game / relative).resolve(), target)
                done += size
                continue
            except OSError as error:
                if error.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK):
                    raise
        with open(game / relative, "rb") as reader, open(target, "wb") as writer:
            while chunk := reader.read(8 * 1024 * 1024):
                report.check()
                writer.write(chunk)
                done += len(chunk)
                report.percent(20 + 78 * done / max(total, 1))
        report.percent(20 + 78 * done / max(total, 1))


def replace(source, target):
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    os.rename(source, target)


def attach_libraries(game_dir):
    """Games look for system libraries in libs/ beside app.elf; one shared copy serves them all."""
    target = game_dir / "libs"
    if target.is_symlink():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    try:
        target.symlink_to(RUNTIME / "libs", target_is_directory=True)
    except OSError:
        shutil.copytree(RUNTIME / "libs", target)


def convert(folder, report=None, relink=True):
    """Converts a game folder. Returns (converted game folder, title, warnings)."""
    with in_use(exclusive=True):
        return convert_game(folder, report, relink)


def convert_game(folder, report=None, relink=True):
    report = report or Report()
    if relink:
        require_runtime()
    game, executable = find_game(folder)
    roms = ROMS.resolve()
    if roms.is_relative_to(game):
        raise AddonError("Choose the game's own folder, not a folder that contains /userdata/roms/ps5.")
    existing = game.parent if game.name == "app0" and game.parent.suffix.lower() == ".ps5" else None
    title, title_id = read_metadata(game, existing.stem if existing else game.name)
    # converted games get their own entry, next to the game folder as it is
    final = existing or ROMS / safe_name(title, title_id, CONVERTED_SUFFIX if relink else ".ps5")
    if final.resolve() == game and not is_our_link(final):
        raise AddonError(f"The converted game would replace this folder. Rename {game.name} first, then convert it.")
    if ROMS.is_symlink() and not ROMS.exists():
        raise AddonError("The drive with your PS5 games (/userdata/roms/ps5) is not connected.")
    ROMS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    work_parent = final.parent if existing else ROMS
    for stale in work_parent.glob(".anyps5-*"):
        if time.time() - stale.stat().st_mtime > 86400:
            shutil.rmtree(stale, ignore_errors=True)
    work = Path(tempfile.mkdtemp(prefix=".anyps5-", dir=work_parent))
    to_intel = needs_intel()
    try:
        with open(LOGS / "anyps5-convert.log", "w", encoding="utf-8") as log:
            log.write(f"{title} [{title_id}] from {game}, AnyPS5 {runtime_version()}, to_intel={to_intel}\n")
            staging, output = work / "input", work / "output"
            staging.mkdir()
            (output / "app0").mkdir(parents=True)
            report.percent(2)
            warnings = []
            if relink:
                main, arguments, warnings = stage_inputs(game, executable, staging, log, report)
                report.percent(8)
                report.message(f"Converting {title}" + (" for an Intel CPU" if to_intel else ""))
                command = [RUNTIME / "relinker"] + (["--to-intel"] if to_intel else []) + arguments
                code, tail = run_logged(command + [main, output / "app.elf"], log, report, cwd=staging)
                if code != 0 or not (output / "app.elf").is_file():
                    raise AddonError(f"AnyPS5 could not convert {title}.\n\n" + "\n".join(tail[-4:]))
            report.percent(20)
            if existing:
                for old in list(game.rglob("*" + GUEST_SUFFIX)):
                    old.unlink()
                for module in (output / "app0").rglob("*"):
                    if module.is_file():
                        target = game / module.relative_to(output / "app0")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(module, target)
                shutil.rmtree(output / "app0")
            else:
                copy_resources(game, output / "app0", report)
                report.check()
            (output / "anyps5-addon.json").write_text(json.dumps(
                {"title": title, "titleId": title_id, "anyps5": runtime_version(), "toIntel": to_intel, "naming": NAMING},
                ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            if is_our_link(final):
                final.unlink()
            final.mkdir(exist_ok=True)
            for item in sorted(output.iterdir()):
                replace(item, final / item.name)
            if relink:
                os.chmod(final / "app.elf", 0o755)
                attach_libraries(final)
            for warning in warnings:
                log.write(f"warning: {warning}\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    try:
        add_to_gamelist(final, f"{title} (AnyPS5)" if relink else title)
    except (OSError, ET.ParseError) as error:
        warnings.append(f"The game list was left as it was ({error}), so the title may show as a folder name")
    if relink and KYTY.is_file():
        with contextlib.suppress(OSError):
            choose_anyps5()
    report.percent(100)
    return final, title, warnings


def all_games():
    if not ROMS.is_dir():
        return []
    return [p for p in ROMS.iterdir() if p.suffix.lower() == ".ps5"
            or p.suffix.lower() in emulators.PROGRAMS and p.is_file()]


def games_without_artwork():
    """The games in the list that have no picture or box yet, for the converter to point out."""
    try:
        root = ET.parse(ROMS / "gamelist.xml").getroot()
    except (OSError, ET.ParseError):
        return []
    games = {f"./{path.name}": path for path in all_games()}
    found = []
    for entry in root.findall("game"):
        key = entry.findtext("path") or ""
        # the game's own icon, put in when it was added, is not artwork from a scrape
        pictures = [(entry.findtext(field) or "").strip() for field in ("image", "thumbnail", "boxart")]
        if key in games and (entry.findtext("hidden") or "").lower() != "true" and not any(
                picture and not picture.startswith(key + "/") for picture in pictures):
            found.append(games[key])
    listed = {entry.findtext("path") for entry in root.findall("game")}
    return found + [path for key, path in games.items() if key not in listed]


# ------------------------------------------------- updates and DLC from /userdata/updates_dlc/ps5-content
def content_plan():
    """The updates and DLC that can be added to converted games: [(text, action)]."""
    plan = []
    updates, addons = content.updates(), content.addons()
    for rom in converted_games():
        folder = rom / "app0"
        title_id = read_metadata(folder, "")[1]
        newest = max((u for u in updates if u.title_id == title_id), key=lambda u: content.version_key(u.version),
                     default=None)
        if newest and content.needs(newest, folder):
            plan.append((f"{rom.stem}: update {content.game_version(folder) or '?'} to {newest.version}",
                         ("update", newest, rom, folder)))
        listed = rom / content.ENTITLEMENTS
        have = listed.read_text(errors="replace") if listed.is_file() else ""
        for addon in (a for a in addons if a.title_id == title_id):
            if addon.label not in have:
                plan.append((f"{rom.stem}: DLC {addon.title}", ("dlc", addon, rom, folder)))
    return plan


def add_content(chosen, report=None):
    """Adds the chosen updates and DLC. Returns (lines for the report, problems)."""
    report = report or Report()
    done, problems, copied = [], [], 0
    to_convert = set()
    for kind, item, rom, folder in chosen:
        try:
            if kind == "update":
                report.message(f"Adding update {item.version} to {rom.stem}")
                copied += content.apply_update(item, folder, report).copied
                done.append(f"{rom.stem}: updated to {item.version}")
                to_convert.add(rom)
            else:
                report.message(f"Adding {item.title} to {rom.stem}")
                content.write_entitlements(rom, [item.label])
                done.append(f"{rom.stem}: DLC {item.title}")
        except (OSError, ValueError) as error:
            problems.append(f"{rom.stem}: {item.title}: {error}")
    for rom in sorted(to_convert):
        try:
            report.message(f"Converting {rom.stem} again")
            convert(rom, report)
        except AddonError as error:
            problems.append(f"{rom.stem}: updated, but not converted again: {error}")
    if copied:
        done.append(f"{copied} files were copied, because they are on another drive than the game")
    return done, problems


# ------------------------------------------------- fake PKG packages, unpacked with ps5-pkg-extract
PKG_TOOL_DIR = HOME / "tools/ps5-pkg-extract"
PKG_TOOL = PKG_TOOL_DIR / "ps5-pkg-extract"
PKG_RELEASE = re.compile(r"pkg-extract-[0-9A-Za-z._-]+")
PS5_PKG, PS4_PKG = b"\x7fFIH", b"\x7fCNT"


def pkg_tool(report):
    """The extractor, downloaded from PS5 on Batocera's releases the first time, and again when there is a newer one."""
    current = (PKG_TOOL_DIR / ".version").read_text().strip() if (PKG_TOOL_DIR / ".version").is_file() else ""
    try:
        releases = ask_github(f"https://api.github.com/repos/{NIGHTLY_REPO}/releases?per_page=50", NIGHTLY_REPO)
        found = [r for r in releases if PKG_RELEASE.fullmatch(r.get("tag_name") or "") and not r.get("draft")]
    except AddonError:
        if PKG_TOOL.is_file():
            return PKG_TOOL
        raise
    if not found:
        if PKG_TOOL.is_file():
            return PKG_TOOL
        raise AddonError("The PKG extractor has not been published yet. Try again in a few minutes.")
    newest = max(found, key=lambda r: r["tag_name"])
    if newest["tag_name"] == current and PKG_TOOL.is_file():
        return PKG_TOOL
    asset = next((a for a in newest.get("assets", []) if a.get("name", "").endswith("-linux-x64.tar.gz")), None)
    digest = (asset or {}).get("digest", "").removeprefix("sha256:")
    if not asset or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise AddonError("The PKG extractor's download has no checksum, so it was not used.")
    with tempfile.TemporaryDirectory(dir=HOME) as work:
        archive = Path(work) / asset["name"]
        download(asset["browser_download_url"], archive, report)
        if sha256(archive) != digest:
            raise AddonError("The PKG extractor's download did not match its checksum, so it was not used.")
        with tarfile.open(archive) as tar:
            tar.extractall(work, filter="data")
        program = Path(work) / "ps5-pkg-extract/ps5-pkg-extract"
        if not program.is_file():
            raise AddonError("The PKG extractor's download did not hold the extractor.")
        os.chmod(program, 0o755)
        if PKG_TOOL_DIR.exists():
            shutil.rmtree(PKG_TOOL_DIR)
        PKG_TOOL_DIR.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(program.parent), PKG_TOOL_DIR)
    (PKG_TOOL_DIR / ".version").write_text(newest["tag_name"] + "\n")
    return PKG_TOOL


def package_kind(path):
    try:
        with open(path, "rb") as file:
            magic = file.read(4)
    except OSError:
        return None
    return "ps5" if magic == PS5_PKG else "ps4" if magic == PS4_PKG else None


PKG_SUFFIXES = (".pkg", ".fpkg", ".exfat")


def is_image(path):
    return path.suffix.lower() == ".exfat"


def image_folder(image):
    """The game, update or DLC folder in an exFAT image."""
    found = image.find(lambda folder: image.child(folder, "sce_sys", "param.json") or image.child(folder, "eboot.bin"))
    if not found:
        raise AddonError("There is no PS5 game, update or DLC in this image: no sce_sys/param.json and no eboot.bin.")
    if len(found) > 1:
        raise AddonError("There is more than one game in this image: " + ", ".join(folder.name for folder in found))
    return found[0]


def image_info(path):
    """What an exFAT image holds, in the words package_info uses for packages."""
    try:
        with exfat.Image(path) as image:
            folder = image_folder(image)
            param = image.child(folder, "sce_sys", "param.json")
            try:
                data = json.loads(b"".join(image.chunks(param)).decode("utf-8-sig")) if param else {}
            except ValueError:
                data = {}
            data = data if isinstance(data, dict) else {}
            return {"game": image.child(folder, "eboot.bin") is not None, "titleId": str(data.get("titleId") or ""),
                    "title": content.title_of(data, folder.name or path.stem),
                    "size": sum(entry.length for _, entry in image.walk(folder) if not entry.folder)}
    except (exfat.ImageError, OSError) as error:
        raise AddonError(f"The image could not be read: {error}.") from error


def unpack_image(path, work, size, report):
    def progress(done):
        report.check()
        report.percent(100 * done / max(size, 1))

    try:
        with exfat.Image(path) as image:
            image.extract(image_folder(image), work, progress)
    except (exfat.ImageError, OSError) as error:
        raise AddonError(f"The image could not be unpacked: {error}.") from error


def game_packages():
    """The packages and exFAT images in /userdata/roms/ps5."""
    return sorted(p for p in ROMS.iterdir() if p.suffix.lower() in PKG_SUFFIXES and p.is_file()) if ROMS.is_dir() else []


def content_packages():
    """The packages and exFAT images in the update and DLC folders, with where each one is unpacked."""
    found = []
    for top in (content.UPDATES, content.DLC):
        for path in sorted(top.rglob("*")) if top.is_dir() else []:
            if path.suffix.lower() in PKG_SUFFIXES and path.is_file() and len(path.relative_to(top).parts) <= 3:
                found.append(path)
    return found


def package_info(tool, path):
    if is_image(path):
        return image_info(path)
    if package_kind(path) == "ps4":
        raise AddonError("This is a PS4 package, not a PS5 one.")
    if package_kind(path) != "ps5":
        raise AddonError("This is not a PS5 package.")
    answer = subprocess.run([str(tool), "info", str(path)], capture_output=True, text=True, errors="replace",
                            env={**os.environ, "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1"}, check=False)
    if answer.returncode == 3:
        reason = (answer.stderr.strip().splitlines() or [""])[-1]
        raise AddonError("It could not be opened as a package."
                         + (f"\nThe extractor says: {reason}" if reason else ""))
    if answer.returncode != 0:
        raise AddonError((answer.stderr.strip().splitlines() or ["The extractor failed."])[-1])
    try:
        return json.loads(answer.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as error:
        raise AddonError("The extractor gave an answer that could not be read.") from error


def unpack(tool, path, target, size, report):
    """Unpacks the package into target, which must not exist yet. A failed unpack leaves nothing behind."""
    free = shutil.disk_usage(target.parent).free
    if size and free < size + 512 * 1024 * 1024:
        raise AddonError(f"Not enough free space: it needs {size / 1e9:.1f} GB and only {free / 1e9:.1f} GB is free.")
    work = target.with_name(f".{target.name}.unpacking")
    shutil.rmtree(work, ignore_errors=True)
    if is_image(path):
        try:
            unpack_image(path, work, size, report)
            os.replace(work, target)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        return
    LOGS.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen([str(tool), "extract", str(path), str(work)], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, errors="replace",
                               env={**os.environ, "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1"})
    try:
        for line in process.stdout:
            report.check()
            if line.startswith("@@progress "):
                with contextlib.suppress(ValueError):
                    report.percent(int(line.split()[1]))
        process.wait()
    except BaseException:
        process.kill()
        process.wait()
        shutil.rmtree(work, ignore_errors=True)
        raise
    if process.returncode != 0:
        shutil.rmtree(work, ignore_errors=True)
        text = process.stderr.read().strip().splitlines()
        with open(LOGS / "pkg-extract.log", "a", encoding="utf-8") as log:
            log.write(f"{path}: exit {process.returncode}\n" + "\n".join(text) + "\n")
        raise AddonError(text[-1] if text else "The extractor failed.")
    os.replace(work, target)


def unpack_games(packages, report=None):
    """Unpacks game packages and exFAT images from /userdata/roms/ps5 into game folders beside them.
    Returns ([(package, game folder, title)], problems)."""
    report = report or Report()
    # exFAT images need no extractor
    tool = None if all(is_image(path) for path in packages) else pkg_tool(report)
    done, problems = [], []
    for path in packages:
        try:
            report.message(f"Looking at {path.name}")
            info = package_info(tool, path)
            if not info.get("game"):
                raise AddonError("This is an update or DLC, not a game: put it in "
                                 f"{content.UPDATES if str(info.get('category', '')).startswith('gp') else content.DLC}.")
            if not info.get("readable", True):
                raise AddonError(encrypted_message(info))
            title = info.get("title") or path.stem
            target = ROMS / safe_name(title, re.sub(r"[^A-Za-z0-9_-]", "", info.get("titleId") or ""))
            if target.exists():
                raise AddonError(f"{target.name} is already there.")
            report.message(f"Unpacking {title}")
            unpack(tool, path, target, info.get("size") or 0, report)
            with contextlib.suppress(OSError, ET.ParseError):
                add_to_gamelist(target, title)
            done.append((path, target, title))
        except AddonError as error:
            problems.append(f"{path.name}: {error}")
    return done, problems


def unpack_content(packages, report=None):
    """Unpacks update and DLC packages and exFAT images into folders beside them. Returns (lines, problems)."""
    report = report or Report()
    # exFAT images need no extractor
    tool = None if all(is_image(path) for path in packages) else pkg_tool(report)
    done, problems = [], []
    for path in packages:
        target = path.with_suffix("")
        try:
            if (target / "sce_sys/param.json").is_file():
                raise AddonError("already unpacked")
            report.message(f"Looking at {path.name}")
            info = package_info(tool, path)
            if info.get("game") and not is_image(path):
                raise AddonError(f"This is a game, not an update or DLC: put it in {ROMS}.")
            if not info.get("readable", True):
                raise AddonError(encrypted_message(info))
            report.message(f"Unpacking {info.get('title') or path.stem}")
            unpack(tool, path, target, info.get("size") or 0, report)
            done.append(f"{path.name}: unpacked")
        except AddonError as error:
            problems.append(f"{path.name}: {error}")
    return done, problems


def encrypted_message(info):
    """Why a package cannot be unpacked, in the extractor's own words."""
    reason = (info.get("reason") or "").strip()
    return ("Its contents are encrypted, so it cannot be unpacked. Only fake packages (fPKG) can be."
            + (f"\nThe extractor says: {reason}" if reason else ""))


def hide_in_gamelist(paths):
    """Hides entries of the game list, such as packages that were unpacked and kept."""
    with gamelist_lock():
        path = ROMS / "gamelist.xml"
        root = ET.parse(path).getroot() if path.is_file() and path.stat().st_size else ET.Element("gameList")
        for item in paths:
            key = f"./{item.name}"
            entry = next((g for g in root.findall("game") if g.findtext("path") == key), None)
            if entry is None:
                entry = ET.SubElement(root, "game")
                ET.SubElement(entry, "path").text = key
            hidden = entry.find("hidden")
            if hidden is None:
                hidden = ET.SubElement(entry, "hidden")
            hidden.text = "true"
        write_gamelist(root)


def converted_games():
    if not ROMS.is_dir():
        return []
    return sorted(p for p in ROMS.glob("*.ps5") if (p / "app.elf").is_file() and not p.is_symlink())


# ------------------------------------------------- game folders copied in as they are
def is_our_link(path):
    """The links made below are relative, unlike the ones people make."""
    return path.is_symlink() and not os.path.isabs(os.readlink(path))


def plain_games():
    """(folder copied into /userdata/roms/ps5, [games in it]) for folders that EmulationStation would look into."""
    for top in sorted(ROMS.iterdir()) if ROMS.is_dir() else []:
        if top.name.startswith(".") or top.suffix.lower() in emulators.EXTENSIONS or not top.is_dir():
            continue
        games, level = [], [top]
        for _ in range(4):
            following = []
            for folder in level:
                if game_files(folder) or (folder / "app.elf").is_file() and (folder / "libs").is_dir():
                    games.append(folder)
                    continue
                with contextlib.suppress(OSError):
                    following += [p for p in sorted(folder.iterdir()) if not p.name.startswith(".")
                                  and p.suffix.lower() not in emulators.EXTENSIONS
                                  and p.is_dir() and not p.is_symlink()]
            level = following[:500]
        if games:
            yield top, games


def listed_files(game):
    """Everything in a game folder that EmulationStation would show as a game."""
    for folder, folders, files in os.walk(game):
        for name in files + folders:
            if not name.startswith(".") and os.path.splitext(name)[1].lower() in emulators.EXTENSIONS:
                yield Path(folder, name)
        folders[:] = [name for name in folders if not name.startswith(".")
                      and os.path.splitext(name)[1].lower() not in emulators.EXTENSIONS]


def tidy_games():
    """Shows every game folder as one game with its name and icon. Nothing is moved or renamed.

    A folder gets a "<title> [<id>].ps5" link beside it, and the files inside it are hidden in the game list.
    Older converted games get their AnyPS5 name first. Returns whether the game list changed."""
    renamed = rename_converted() if ROMS.is_dir() else False
    with gamelist_lock():
        if not ROMS.is_dir():
            return False
        path = ROMS / "gamelist.xml"
        before = path.read_bytes() if path.is_file() else b""
        links = {}
        for link in ROMS.glob("*.ps5"):
            if is_our_link(link) and not (link.is_dir() and (game_files(link) or (link / "app.elf").is_file())):
                link.unlink()
            elif link.is_symlink():
                links[link.resolve()] = link
        linked_now, hide = False, []
        for _, games in plain_games():
            for game in games:
                title, title_id = read_metadata(game_files(game) or game, game.name)
                link = links.get(game.resolve())
                if link is None:
                    link = ROMS / safe_name(title, title_id)
                    if os.path.lexists(link):
                        # taken, by another game's link or by a folder
                        link = ROMS / f"{game.name}.ps5"
                    if not link.exists() and not link.is_symlink():
                        try:
                            link.symlink_to(game.relative_to(ROMS), target_is_directory=True)
                            linked_now = True
                        except OSError:
                            # the drive cannot hold links: its eboot.bin stays visible, with the game's name
                            files = game_files(game)
                            link = files / "eboot.bin" if files else game / "app.elf"
                            add_to_gamelist(link, title)
                    links[game.resolve()] = link
                hide += [file for file in listed_files(game) if file != link]
        for game in all_games():
            if game.is_dir() and game_files(game):
                add_to_gamelist(game, read_metadata(game_files(game), game.stem)[0])
        root = ET.parse(path).getroot() if path.is_file() and path.stat().st_size else ET.Element("gameList")
        wanted = {f"./{file.relative_to(ROMS)}" for file in hide}
        for entry in root.findall("game"):
            key = entry.findtext("path") or ""
            if {item.tag for item in entry} == {"path", "hidden"} and "/" in key[2:] and not (ROMS / key).exists():
                root.remove(entry)
            wanted.discard(key)
            # games are marked for Kid mode from their age rating, once; changes made in EmulationStation stay
            if key.endswith(".ps5") and "/" not in key[2:]:
                with contextlib.suppress(OSError):
                    mark_kid_game(entry, ROMS / key[2:])
            # a game with a combined picture shows it, also when it was made before that was the rule
            made = (entry.findtext("mix") or "").strip()
            if made.endswith("-mix.png") and (ROMS / made).is_file() and (entry.findtext("image") or "") != made:
                show_picture(entry, "image", made)
        for key in sorted(wanted):
            entry = ET.SubElement(root, "game")
            ET.SubElement(entry, "path").text = key
            ET.SubElement(entry, "hidden").text = "true"
        if len(root) or before:
            write_gamelist(root)
        return renamed or linked_now or (path.read_bytes() if path.is_file() else b"") != before


def untidy_games():
    """Takes back what tidy_games did. The game folders themselves are not touched."""
    with gamelist_lock():
        for link in ROMS.glob("*.ps5") if ROMS.is_dir() else []:
            if is_our_link(link):
                link.unlink()
        path = ROMS / "gamelist.xml"
        if not path.is_file() or not path.stat().st_size:
            return False
        root = ET.parse(path).getroot()
        for entry in root.findall("game"):
            if {item.tag for item in entry} == {"path", "hidden"} and "/" in (entry.findtext("path") or "")[2:]:
                root.remove(entry)
        write_gamelist(root)
        return True


# ---------------------------------------------------------- EmulationStation

def add_to_gamelist(game_dir, title):
    with gamelist_lock():
        if not game_dir.is_relative_to(ROMS) and game_dir.parent.resolve() != ROMS.resolve():
            return
        path = ROMS / "gamelist.xml"
        root = ET.parse(path).getroot() if path.is_file() and path.stat().st_size else ET.Element("gameList")
        key = f"./{game_dir.relative_to(ROMS) if game_dir.is_relative_to(ROMS) else game_dir.name}"
        entry = next((g for g in root.findall("game") if g.findtext("path") == key), None)
        if entry is None:
            entry = ET.SubElement(root, "game")
            ET.SubElement(entry, "path").text = key
            ET.SubElement(entry, "name").text = title
        files = game_files(game_dir) if game_dir.is_dir() else None
        if not entry.findtext("image") and files and (files / "sce_sys/icon0.png").is_file():
            image = entry.find("image")
            if image is None:
                image = ET.SubElement(entry, "image")
            image.text = f"{key}/{(files / 'sce_sys/icon0.png').relative_to(game_dir)}"
        write_gamelist(root)


_gamelist_depth = 0


@contextlib.contextmanager
def gamelist_lock():
    """One change to the game list at a time: the service and the app may change it together."""
    global _gamelist_depth
    if _gamelist_depth:
        _gamelist_depth += 1
        try:
            yield
        finally:
            _gamelist_depth -= 1
        return
    HOME.mkdir(parents=True, exist_ok=True)
    with open(HOME / ".gamelist.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _gamelist_depth = 1
        try:
            yield
        finally:
            _gamelist_depth = 0


def write_gamelist(root, path=None):
    path = path or ROMS / "gamelist.xml"
    ET.indent(root)
    temporary = path.with_name(f".gamelist.xml.{os.getpid()}.new")
    try:
        temporary.write_bytes(b'<?xml version="1.0"?>\n' + ET.tostring(root, encoding="utf-8") + b"\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def scraper_settings():
    return scraper.Settings(HOME / "scraper.conf", ES_CONFIG / "es_settings.cfg")


def game_title(path):
    """The name to look a game up by: the game's own, or a tidied file name."""
    fallback = " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", path.stem).replace("_", " ").split()) or path.stem
    files = game_files(path) if path.is_dir() else None
    return read_metadata(files, fallback)[0] if files else fallback


def mix_templates():
    """{name: folder}: the templates that come with the add-on, and any added to its mix folder."""
    return mix.templates(HOME / "mix")


def default_mix(settings=None):
    """The combined picture template chosen in the settings, or "none"."""
    wanted = (settings or scraper_settings()).get("MIX", "Playstation 5")
    templates = mix_templates()
    if wanted == "none" or not templates:
        return "none"
    return wanted if wanted in templates else next(iter(templates))


def own_picture(stem):
    """The game's own picture (a screenshot) saved by the scraper, or None."""
    return next((p for p in sorted((ROMS / "images").glob(f"{glob.escape(stem)}-image.*"))), None)


def show_picture(entry, field, value):
    item = entry.find(field)
    if item is None:
        item = ET.SubElement(entry, field)
    item.text = value


def make_mix(entry, name):
    """Draws the combined picture for a game list entry from its artwork. Returns the gamelist path, or ''."""
    folder = mix_templates().get(name)
    if folder is None:
        return ""
    stem = Path(entry.findtext("path") or "game").stem
    pictures = {}
    # the 3D box when that is the chosen box and the game has one
    box_fields = ("boxart", "thumbnail") if scraper_settings().get("BOX", "front") == "3d" else ("thumbnail",)
    for kind, field in (("fanart", "fanart"), ("screenshot", "image"), *(("box", f) for f in reversed(box_fields)),
                        ("logo", "marquee"), ("disc", "cartridge")):
        value = (entry.findtext(field) or "").strip()
        file = (ROMS / value).resolve() if value.startswith("./") else Path(value)
        if field == "image" and file.name.endswith("-mix.png"):
            file = own_picture(stem) or file  # the picture is the mix itself: use the screenshot behind it
        if value and file.is_file() and not file.name.endswith("-mix.png"):
            pictures[kind] = file
    target = ROMS / "images" / f"{stem}-mix.png"
    try:
        made = mix.render(folder, pictures, target)
    except (OSError, ValueError, ImportError, ET.ParseError):
        made = False
    return f"./images/{target.name}" if made else ""


def current_artwork(path):
    """{gamelist field: file} for the artwork a game has now."""
    try:
        root = ET.parse(ROMS / "gamelist.xml").getroot()
    except (OSError, ET.ParseError):
        return {}
    entry = next((g for g in root.findall("game") if g.findtext("path") == f"./{path.name}"), None)
    found = {}
    for field in [slot[0] for slot in scraper.SLOTS] + ["mix"] if entry is not None else ():
        value = (entry.findtext(field) or "").strip()
        file = (ROMS / value).resolve() if value.startswith("./") else Path(value)
        if value and file.is_file():
            found[field] = str(file)
    return found


KID_AGE = 10  # rated for this age or younger: shown in EmulationStation's Kid mode


def age_level(path):
    """The age the game is rated for, from its own details (sce_sys/param.json ageLevel), or None."""
    for folder in (path / "app0", path, *([game_files(path)] if path.is_dir() and game_files(path) else [])):
        try:
            level = json.loads((folder / "sce_sys/param.json").read_text(encoding="utf-8-sig")).get("ageLevel")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(level, dict):
            level = level.get("default", level.get("US", max((v for v in level.values() if isinstance(v, int)),
                                                              default=None)))
        if isinstance(level, int) and not isinstance(level, bool) and 0 <= level <= 21:
            return level
    return None


def mark_kid_game(entry, path):
    """Sets the entry's kidgame from the game's age rating, unless the person set it themselves. Returns whether it
    changed."""
    if entry.find("kidgame") is not None:
        return False
    level = age_level(path)
    if level is None:
        return False
    ET.SubElement(entry, "kidgame").text = "true" if level <= KID_AGE else "false"
    return True


def game_id(path):
    """The game's ID (PPSA01234), from its own details or else from its name."""
    for folder in (path / "app0", path):
        if (folder / "sce_sys/param.json").is_file():
            found = read_metadata(folder, "")[1]
            if found:
                return found
    match = re.search(r"\b([A-Z]{4}\d{5})\b", path.name)
    return match.group(1) if match else ""


def own_artwork(path):
    """[(kind, file)]: the pictures in the game's own folder. pic0 and pic1 are its backgrounds, icon0 its icon."""
    folder = next((f for f in (path / "app0" / "sce_sys", path / "sce_sys") if f.is_dir()), None)
    found = []
    for name in ("pic0", "pic1"):
        for picture in sorted(folder.glob(f"{name}.*")) if folder else ():
            if picture.suffix.lower() in (".png", ".jpg", ".jpeg"):
                found += [("fanart", picture), ("screenshot", picture)]
    for picture in sorted(folder.glob("icon0.*")) if folder else ():
        if picture.suffix.lower() in (".png", ".jpg", ".jpeg"):
            found.append(("box", picture))
    return found


def scrape(games, report=None, title=None, choose=None):
    """Gets artwork and details for games. With choose(title, choices), the artwork is picked for each game.
    Returns (lines to show, {site: problem})."""
    report = report or Report()
    settings = scraper_settings()
    scraper.RELAY = log_relay()  # the add-on's own artwork comes through the same relay as the logs
    finder = scraper.Scraper(settings, report, HOME)
    templates, default = mix_templates(), default_mix(settings)
    # the default template first, so it is the one ticked
    mixes = [(name, mix.sample(folder)) for name, folder in sorted(templates.items(), key=lambda t: t[0] != default)]
    if not finder.sites:
        raise AddonError("No site is ready to use. Open the scraper settings first.")
    lines = []
    for number, path in enumerate(games):
        report.percent(100 * number / len(games))
        name = title or game_title(path)
        found, sources = finder.look_up(name, game_id(path))
        # the game's own pictures come after the sites', and are there even when no site knows the game
        own = own_artwork(path) if path.is_dir() else []
        found["pictures"] += [{"site": "From the game", "kind": kind, "url": file.as_uri()} for kind, file in own]
        if not sources and own:
            sources = ["the game's own pictures"]
        if not sources:
            lines.append(f"{name}: not found")
            continue
        media = finder.media(found, ROMS, path.stem, name, choose, current_artwork(path) if choose else None,
                             mixes if choose else ())
        if media is None:
            lines.append(f"{name}: skipped")
            continue
        template = media.pop("_mix", None) if choose else default
        # read again for every game, so a cancelled run keeps what it finished
        with gamelist_lock():
            add_to_gamelist(path, name)
            root = ET.parse(ROMS / "gamelist.xml").getroot()
            key = f"./{path.name}"
            entry = next(g for g in root.findall("game") if g.findtext("path") == key)
            for field, value in {**{f: found[f][0] for f in scraper.DETAILS if found.get(f)}, **media}.items():
                item = entry.find(field)
                if item is None:
                    item = ET.SubElement(entry, field)
                own = (item.text or "").startswith((f"{key}/", "./images/", "./videos/"))
                # pictures the user chose elsewhere stay, unless they picked a new one here
                if field not in media or not item.text or own or choose:
                    item.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value))
            mark_kid_game(entry, path)
            if template and template != "none":
                made = make_mix(entry, template)
                if made:
                    show_picture(entry, "mix", made)
                    # the combined picture is what EmulationStation shows for the game
                    show_picture(entry, "image", made)
                    media["mix"] = made
            elif template == "none" and choose and entry.find("mix") is not None:
                entry.remove(entry.find("mix"))
                if (entry.findtext("image") or "").endswith("-mix.png"):
                    picture = own_picture(path.stem)
                    if picture is not None:
                        show_picture(entry, "image", f"./images/{picture.name}")
                    else:
                        entry.remove(entry.find("image"))
            write_gamelist(root)
        lines.append(f"{name}: {', '.join(sources)}" + (f" ({len(media)} pictures saved)" if media
                                                       else " (details only, no new pictures)"))
    return lines, {scraper.SITES[name]: problem for name, problem in finder.problems.items()}


def refresh_game_list():
    """Asks the running EmulationStation to reload; it does so once the file manager or the converter closes."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:1234/reloadgames", timeout=3):
            return True
    except OSError:
        return False


# --------------------------------------------------------------------- launch

SDL_KEYS = {
    "b": "a", "a": "b", "x": "y", "y": "x", "l2": "lefttrigger", "r2": "righttrigger",
    "l3": "leftstick", "r3": "rightstick", "pageup": "leftshoulder", "pagedown": "rightshoulder",
    "start": "start", "select": "back", "up": "dpup", "down": "dpdown", "left": "dpleft",
    "right": "dpright", "joystick1up": "lefty", "joystick1left": "leftx", "joystick2up": "righty",
    "joystick2left": "rightx", "hotkey": "guide",
}


def find_pad_config(name, guid):
    paths = [TMP / "es_input_players.cfg", ES_CONFIG / "es_input.cfg",
             ROOT / "usr/share/emulationstation/es_input.cfg"]
    configs = []
    for path in paths:
        try:
            configs += ET.parse(path).getroot().findall("inputConfig")
        except (OSError, ET.ParseError):
            pass
    for test in (lambda c: c.get("deviceGUID") == guid and c.get("deviceName") == name,
                 lambda c: c.get("deviceGUID") == guid, lambda c: c.get("deviceName") == name):
        for config in configs:
            if config.get("type") == "joystick" and test(config):
                return config
    return None


def sdl_mapping(name, guid):
    """The controller as configured in EmulationStation, in SDL's mapping format."""
    config = find_pad_config(name, guid)
    if config is None:
        return None
    parts, used, hotkey = [guid, name.replace(",", "."), "platform:Linux"], set(), None
    for item in config.findall("input"):
        key, kind, number = item.get("name"), item.get("type"), item.get("id")
        value = int(item.get("value") or 0)
        target = SDL_KEYS.get(key)
        if target is None:
            continue
        if kind == "button":
            if key == "hotkey":
                hotkey = number
                continue
            used.add(number)
            parts.append(f"{target}:b{number}")
        elif kind == "hat":
            parts.append(f"{target}:h{number}.{value}")
        elif kind == "axis":
            if key.startswith("joystick"):
                parts.append(f"{target}:a{number}{'~' if value > 0 else ''}")
            elif target.startswith("dp"):
                parts.append(f"{target}:{'-' if value < 0 else '+'}a{number}")
            elif "trigger" in target:
                parts.append(f"{target}:a{number}{'~' if value < 0 else ''}")
            else:
                parts.append(f"{target}:a{number}")
    if hotkey is not None and hotkey not in used:
        parts.append(f"guide:b{hotkey}")
    return ",".join(parts) + ","


def link_saves(game_dir):
    """Points the game's save folders at /userdata/saves/ps5, so deleting a game keeps its saves."""
    for name in SAVE_DIRS:
        local, saved = game_dir / name, SAVES / game_dir.stem / name
        if local.is_symlink() or local.exists():
            if local.is_symlink():
                Path(os.path.realpath(local)).mkdir(parents=True, exist_ok=True)
            continue
        saved.mkdir(parents=True, exist_ok=True)
        try:
            local.symlink_to(saved, target_is_directory=True)
        except OSError:
            pass


def hotkeys(*arguments):
    tool = shutil.which("hotkeygen")
    if tool:
        subprocess.run([tool, *arguments], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=10, check=False)


def game_environment(options):
    environment = dict(os.environ)
    environment.update({
        "HOME": str(USERDATA / "system"),
        "ANYPS5_FULLSCREEN": "1",
        "ANYPS5_LANGUAGE": "auto",
    })
    # a dump holds the whole game, so every PlayGo chunk is there; anyps5.conf can say otherwise
    environment.setdefault("APS5_PLAYGO_UNLISTED_CHUNKS", "installed")
    # EmulationStation numbers buttons without HIDAPI, and the mappings below use its numbers
    environment["SDL_JOYSTICK_HIDAPI"] = "0"
    if environment.get("SDL_GAMECONTROLLERCONFIG"):
        # made by Batocera's launcher
        return environment
    mappings = []
    for player in range(1, 5):
        name, guid = options.get(f"p{player}name"), options.get(f"p{player}guid")
        line = sdl_mapping(name, guid) if name and guid else None
        if line and line not in mappings:
            mappings.append(line)
    if mappings:
        environment["SDL_GAMECONTROLLERCONFIG"] = "\n".join(mappings)
    return environment


def launch_failed(text):
    """EmulationStation shows this file when the command ends with 250."""
    (TMP / "launch_error.log").write_text(text, encoding="utf-8")
    print(text, file=sys.stderr)
    return 250


def game_files(rom):
    """The folder with the game's own eboot.bin."""
    return next((path for path in (rom / "app0", rom, rom / "sce_module") if (path / "eboot.bin").is_file()), None)


def game_of_file(path):
    """The game folder, when a file inside a game was picked instead of the game."""
    if not path.is_file():
        return path
    folder = path.parent
    if path.name == "param.json" and folder.name == "sce_sys":
        folder = folder.parent
    elif path.name == "eboot.bin" and folder.name == "sce_module":
        folder = folder.parent
    elif path.name != "eboot.bin" and not (path.name == "app.elf" and (folder / "libs").is_dir()):
        return path
    if folder.name == "app0" and (folder.parent / "app.elf").is_file():
        folder = folder.parent
    return folder if game_files(folder) or (folder / "app.elf").is_file() else path


def managed_by():
    """"SBUA" or "BUA" when the add-on was installed from that menu, which then updates it, else ""."""
    try:
        return (HOME / ".managed-by").read_text().strip()
    except OSError:
        return ""


def check_converted(rom):
    """Raises an AddonError saying what is wrong when AnyPS5 cannot start this."""
    if (rom / "app.elf").is_file():
        require_batocera()
        if not (rom / "libs/libkernel.prx").is_file():
            raise AddonError("The AnyPS5 libraries are missing. Install the add-on again.")
        return
    if rom.suffix.lower() == ".json":
        raise AddonError(f"{rom.name} is a data file, not a game.")
    require_batocera()
    raise AddonError("This PS5 game is not converted yet. Press F1, open the AnyPS5 converter and choose "
                     "Convert a game folder.")


def play_in_kyty(options):
    """Hands a game that is not converted, or that has KytyPS5 chosen for it, to the KytyPS5 add-on of SBUA or BUA, started the way it starts its own
    games. Returns None when AnyPS5 is to start the game, or to say what is wrong."""
    rom = Path(options.get("rom", "/nonexistent"))
    tool = shutil.which("batocera-launch") or shutil.which("emulatorlauncher")
    if not KYTY.is_file() or not tool or not rom.exists():
        return None
    chosen = emulators.read_game(BATOCERA_CONF, "ps5", options["rom"]).get("emulator")
    if chosen == "anyps5" or chosen != "kyty" and (game_of_file(rom.resolve()) / "app.elf").is_file():
        return None
    command = [tool]
    for name, value in {"system": "ps5", **options, "emulator": "kyty", "core": "kyty"}.items():
        command += [f"-{name}", value]
    os.execv(tool, command)


def launch(arguments):
    play_in_kyty(read_options(arguments))
    code = launch_through_batocera(arguments)
    if code is not None:
        return code
    with in_use():
        return launch_game(arguments)


def launch_through_batocera(arguments):
    """Has Batocera's own launcher start the game, so its controller, display and other options apply.

    Returns None when that did not work and the game still has to be started."""
    tool = shutil.which("batocera-launch") or shutil.which("emulatorlauncher")
    if not tool or read_conf().get("BATOCERA_LAUNCHER", "yes").lower() in ("0", "no", "off", "false"):
        return None
    options = read_options(arguments)
    rom = Path(options.get("rom", "/nonexistent"))
    try:
        check_converted(game_of_file(rom.resolve()))
    except AddonError:
        # launch_game explains what is wrong
        return None
    # the launcher stops without a default emulator, also when another one is asked for
    if not emulators.read_all(BATOCERA_CONF, "ps5", options["rom"]).get("emulator"):
        set_default_emulator()
    command = [tool]
    for name, value in {"system": "ps5", **options, "emulator": "anyps5", "core": "anyps5"}.items():
        command += [f"-{name}", value]
    started = Path(tempfile.mkdtemp(prefix="anyps5-launch-")) / "started"
    script = str(HOME / "anyps5.py")
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, (str(HOME / "launcher"), os.environ.get("PYTHONPATH")))),
        "PYTHONDONTWRITEBYTECODE": "1",
        "ANYPS5_SCRIPT": script,
        "ANYPS5_STOP": f"{sys.executable} {script} stop",
        "ANYPS5_STARTED": str(started),
        "ANYPS5_OPTIONS": json.dumps(options),
    }
    process, cancelled = None, False

    def forward(*_):
        nonlocal cancelled
        cancelled = True
        if process is not None and process.poll() is None:
            stop()
            process.terminate()

    signal.signal(signal.SIGTERM, forward)
    try:
        process = subprocess.Popen(command, env=environment)
        deadline = time.monotonic() + 60
        while process.poll() is None and not started.exists():
            if time.monotonic() > deadline:
                print(f"{tool} did not get to the game within a minute", file=sys.stderr)
                process.terminate()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(10)
                process.kill()
                break
            time.sleep(0.1)
        code = process.wait()
        if started.exists():
            return code
        if cancelled:
            return 0
        print(f"{tool} did not start the game (exit code {code}); starting it directly", file=sys.stderr)
        return None
    except OSError as error:
        print(f"{tool}: {error}", file=sys.stderr)
        return None
    finally:
        shutil.rmtree(started.parent, ignore_errors=True)


def set_default_emulator():
    tool = shutil.which("batocera-settings-set")
    for key in ("ps5.emulator", "ps5.core") if tool else ():
        subprocess.run([tool, key, "kyty" if KYTY.is_file() else "anyps5"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def run_for_batocera(rom=None):
    """Called by Batocera's launcher through the plug-ins in launcher/. rom: the game, when the launcher was started
    by the KytyPS5 add-on's command and not by us."""
    if "ANYPS5_STARTED" in os.environ:
        Path(os.environ["ANYPS5_STARTED"]).touch()
        options = json.loads(os.environ["ANYPS5_OPTIONS"])
    else:
        options = {"system": "ps5", "rom": rom}
    for name in ("ANYPS5_STARTED", "ANYPS5_OPTIONS", "ANYPS5_SCRIPT", "ANYPS5_STOP"):
        os.environ.pop(name, None)
    paths = [path for path in os.environ.pop("PYTHONPATH", "").split(os.pathsep)
             if path and path != str(HOME / "launcher")]
    if paths:
        os.environ["PYTHONPATH"] = os.pathsep.join(paths)
    with in_use():
        return launch_game(options, batocera=True)


def end_with_parent():
    """In the game's process: Batocera's launcher may kill us, and the game must not stay behind."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)


def read_options(arguments):
    options, index = {}, 0
    while index < len(arguments):
        if arguments[index].startswith("-") and index + 1 < len(arguments):
            options[arguments[index].lstrip("-")] = arguments[index + 1]
            index += 2
        else:
            index += 1
    return options


def launch_game(arguments, batocera=False):
    """Starts a game. batocera: its launcher called us, and takes care of hotkeys, power and video mode."""
    options = arguments if batocera else read_options(arguments)
    rom = Path(options.get("rom", "/nonexistent"))
    if not rom.exists():
        return launch_failed("This PS5 game was not found.")
    rom = game_of_file(rom.resolve())
    try:
        check_converted(rom)
    except AddonError as error:
        return launch_failed(str(error))
    environment = game_environment(options)
    folder, command = rom, [str(rom / "app.elf")]
    if not os.access(command[0], os.X_OK):
        os.chmod(command[0], 0o755)
    link_saves(folder)
    environment.update({emulators.ANYPS5_VARIABLES[name]: value
                        for name, value in emulators.read_settings(BATOCERA_CONF, "ps5", options["rom"]).items()})
    environment.update({key: value for key, value in read_conf().items()
                        if key.startswith(("ANYPS5_", "APS5_", "SDL_"))})
    LOGS.mkdir(parents=True, exist_ok=True)
    log_path = LOGS / "anyps5.log"
    process = None

    def forward(*_):
        if process is not None and process.poll() is None:
            process.terminate()

    signal.signal(signal.SIGTERM, forward)
    own = {}
    if not batocera:
        own = {name: value for name, value in emulators.read_all(BATOCERA_CONF, "ps5", options["rom"]).items()
               if name in power.NAMES and value not in ("", "auto")}
    with contextlib.nullcontext() if batocera else power.applied(
            own, emulators.read_shared(BATOCERA_CONF)) as processors:
        if processors:
            # the game inherits this
            with contextlib.suppress(OSError):
                os.sched_setaffinity(0, processors)
        with open(log_path, "wb") as log:
            process = subprocess.Popen(command, cwd=folder, env=environment, preexec_fn=end_with_parent,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            RUN.write_text(json.dumps({"pid": process.pid, "game": str(folder), "stopped": False}))
            try:
                if not batocera:
                    hotkeys("--new-context", "anyps5",
                            json.dumps({"exit": f"{sys.executable} {HOME / 'anyps5.py'} stop"}))
                code = process.wait()
            finally:
                if not batocera:
                    hotkeys("--default-context")
                try:
                    stopped = json.loads(RUN.read_text()).get("stopped", False)
                except (OSError, ValueError):
                    stopped = False
                RUN.unlink(missing_ok=True)
    if code == 0 or stopped or code == -signal.SIGTERM:
        return 0
    ended = f"signal {-code}" if code < 0 else f"exit code {code}"
    lines = [line.strip() for line in log_path.read_text(errors="replace").splitlines()]
    # the run report and the CPU summary are printed on every run
    lines = [line for line in lines if line and not line.startswith("[run-report]") and "host CPU" not in line]
    reason = f"{lines[-1][:300]} ({ended})" if lines else ended
    return launch_failed(f"The game stopped: {reason}\n\nFull log: {log_path}")


def stop():
    try:
        state = json.loads(RUN.read_text())
        pid = int(state["pid"])
        running = Path(os.readlink(f"/proc/{pid}/cwd")) == Path(state["game"])
    except (OSError, ValueError, KeyError):
        return 0
    if not running:
        return 0
    state["stopped"] = True
    RUN.write_text(json.dumps(state))
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            time.sleep(0.1)
            if not RUN.exists():
                return 0
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return 0


# ------------------------------------------------------------ system symlinks

def theme_folders():
    found = {}
    for parent in (ROOT / "usr/share/emulationstation/themes", USERDATA / "themes", ES_CONFIG / "themes"):
        if parent.is_dir():
            for theme in sorted(parent.iterdir()):
                if theme.is_dir() and not theme.name.startswith("."):
                    found[theme.resolve()] = theme.name
    return found


# the theme pictures the user chose: {theme: [file in the theme]}. Without it no theme is touched
ART_CHOICE = HOME / "theme-artwork.json"


def chosen_artwork():
    try:
        saved = json.loads(ART_CHOICE.read_text(encoding="utf-8"))
        return {theme: set(names) for theme, names in saved.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def artwork_offers(report=None):
    """Every PS5 picture that could go in the installed themes: [(theme, file, what it shows, picture)].
    Nothing is put in a theme."""
    import themes
    art, found = themes.Art(HOME), []
    for theme, name in theme_folders().items():
        if report:
            report.check()
            report.message(f"Looking at {name}")
        offers = []
        try:
            themes.install(theme, art, ART_CACHE / name, offers=offers)
        except (OSError, ValueError) as error:
            print(f"{name}: {error}", file=sys.stderr)
        found += [(name, *offer) for offer in offers]
    return found


def choose_theme_artwork(chosen, report=None):
    """Puts exactly these pictures, [(theme, file)], in the themes and takes our others out."""
    saved = {}
    for theme, name in chosen:
        saved.setdefault(theme, []).append(name)
    temporary = ART_CHOICE.with_suffix(".new")
    temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(temporary, ART_CHOICE)
    remove_artwork()
    return add_artwork(report)


def add_artwork(report=None):
    """Puts the PS5 pictures the user chose in the themes; Batocera's own themes lose them at every boot.
    Returns {theme: files added}."""
    import themes
    art, results, chosen = themes.Art(HOME), {}, chosen_artwork()
    for theme, name in theme_folders().items():
        if report:
            report.check()
            report.message(f"Adding PS5 artwork to {name}")
        try:
            if chosen.get(name):
                results[name] = themes.install(theme, art, ART_CACHE / name, chosen[name])
            else:
                themes.uninstall(theme, ART_CACHE / name)
        except (OSError, ValueError) as error:
            print(f"{name}: {error}", file=sys.stderr)
    return results


def remove_artwork():
    import themes
    for theme, name in theme_folders().items():
        themes.uninstall(theme, ART_CACHE / name)


def make_links(links):
    """Returns how many links were created. Files that are not ours are left alone."""
    created = 0
    for target, name in links.items():
        source = HOME / name
        if target.is_symlink() and os.readlink(target) == str(source):
            continue
        if target.is_symlink() and os.readlink(target).startswith(f"{HOME}/"):
            target.unlink()
        if target.is_symlink() or target.exists():
            print(f"left alone, not ours: {target}", file=sys.stderr)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.symlink_to(source)
        except OSError as error:
            print(f"could not link {target}: {error}", file=sys.stderr)
            continue
        created += 1
    return created


# ------------------------------------------- the PS5 system in EmulationStation


# Without the KytyPS5 add-on, ours is the only file for the PS5 system. With it, ours sorts after its
# es_systems_ps5.cfg, as Batocera's launcher goes by the last file for which emulators a system has. Before it, so
# without it, KytyPS5 works at once when it is installed later. KytyPS5's own files are never touched.
ES_SYSTEM, ES_SYSTEM_BESIDE_KYTY = "es_systems_anyps5.cfg", "es_systems_ps5_anyps5.cfg"
ES_FEATURES = "es_features_anyps5.cfg"


def write_es_files():
    """Puts our PS5 system and AnyPS5's options in EmulationStation, in files of our own, and returns whether
    anything changed."""
    beside_kyty = KYTY.is_file()
    wanted = {} if BIGGER.is_file() else {
        ES_SYSTEM_BESIDE_KYTY if beside_kyty else ES_SYSTEM: emulators.systems_xml(beside_kyty),
        ES_FEATURES: emulators.features_xml()}
    changed = False
    for name in (ES_SYSTEM, ES_SYSTEM_BESIDE_KYTY, ES_FEATURES) if ES_CONFIG.is_dir() else ():
        target, text = ES_CONFIG / name, wanted.get(name)
        present = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else None
        if present == text:
            continue
        if text is None:
            target.unlink()
        else:
            fresh = target.with_name(f"{name}.new")
            fresh.write_text(text, encoding="utf-8")
            os.replace(fresh, target)
        changed = True
    plug_in(beside_kyty and not BIGGER.is_file())
    return changed


def plug_in(wanted):
    """Beside the KytyPS5 add-on, EmulationStation may start games with that add-on's command, which does not come
    past us. So Batocera's launcher is told where our plug-ins are, by a .pth file in the folder KytyPS5 puts its own
    in, and converted games get AnyPS5 as their emulator."""
    folder = None
    if wanted:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            folder = subprocess.run([sys.executable, "-c", "import site; print(site.getusersitepackages())"],
                                    env={**os.environ, "HOME": str(USERDATA / "system")}, stdout=subprocess.PIPE,
                                    text=True, timeout=20, check=True).stdout.strip()
    for old in (USERDATA / "system/.local/lib").glob("python3*/site-packages/anyps5bato.pth"):
        if str(old.parent) != folder:
            old.unlink()
    if folder:
        with contextlib.suppress(OSError):
            Path(folder).mkdir(parents=True, exist_ok=True)
            (Path(folder) / "anyps5bato.pth").write_text(f"{HOME / 'launcher'}\n")
        choose_anyps5()


def choose_anyps5():
    """Sets converted games to AnyPS5 in batocera.conf, unless they have an emulator of their own already."""
    lines = []
    for game in converted_games():
        if not emulators.read_game(BATOCERA_CONF, "ps5", str(game)).get("emulator"):
            section = f'ps5["{emulators.conf_name(game)}"]'
            lines += [f"{section}.emulator=anyps5\n", f"{section}.core=anyps5\n"]
    if lines and BATOCERA_CONF.is_file():
        text = BATOCERA_CONF.read_text(encoding="utf-8", errors="surrogateescape")
        if text and not text.endswith("\n"):
            text += "\n"
        BATOCERA_CONF.write_text(text + "".join(lines), encoding="utf-8", errors="surrogateescape")


# ----------------------------------------- the converter in EmulationStation's Ports

PORTS = USERDATA / "roms/ports"
PORT = PORTS / "AnyPs5 Converter and Scraper.sh"
# its name in the first version
OLD_PORT = "AnyPs5 Converter and scraper.sh"
PORT_IMAGE = PORTS / "images/anyps5-converter.png"
# there is no .keys file beside it: the converter reads the controller itself, and one would double every press
PORT_SCRIPT = f"""#!/bin/bash
# Opens the AnyPS5 converter; made by AnyPS5 on Batocera
export ANYPS5_FROM_ES=1
exec "{HOME}/anyps5-converter"
"""


def in_es_menu():
    return read_conf().get("ES_MENU", "yes").lower() not in ("0", "no", "off", "false")


def write_port(wanted):
    """Adds the converter to Ports, or takes it out. Returns whether anything changed."""
    path = PORTS / "gamelist.xml"
    key = f"./{PORT.name}"
    try:
        root = ET.parse(path).getroot() if path.is_file() and path.stat().st_size else ET.Element("gameList")
    except ET.ParseError:
        # not ours to repair; the entry then shows with its file name
        root = None
    if PORTS.is_dir() and OLD_PORT in os.listdir(PORTS):
        (PORTS / OLD_PORT).unlink()
        for game in root.findall("game") if root is not None else []:
            if game.findtext("path") == f"./{OLD_PORT}":
                root.remove(game)
    entries = [game for game in root.findall("game") if game.findtext("path") == key] if root is not None else []
    if wanted:
        if PORTS.is_symlink() and not PORTS.exists():
            # on a drive that is not connected
            return False
        changed = not PORT.is_file() or PORT.read_text(encoding="utf-8", errors="replace") != PORT_SCRIPT
        PORT_IMAGE.parent.mkdir(parents=True, exist_ok=True)
        if changed:
            PORT.write_text(PORT_SCRIPT, encoding="utf-8")
            PORT.chmod(0o755)
        icon = (HOME / app_icon()).read_bytes()
        if not PORT_IMAGE.is_file() or PORT_IMAGE.read_bytes() != icon:
            PORT_IMAGE.write_bytes(icon)
            changed = True
        if root is None or entries:
            return changed
        entry = ET.SubElement(root, "game")
        for name, value in (("path", key), ("name", PORT.stem if anyps5_supported() else app_name()),
                            ("desc", "Converts decrypted PS5 games with AnyPS5 so they run on this PC, and gets their "
                                     "artwork and details." if anyps5_supported()
                             else "Gets artwork and details for your PS5 games."),
                            ("image", f"./images/{PORT_IMAGE.name}"), ("genre", "Tools")):
            ET.SubElement(entry, name).text = value
    else:
        if not PORT.exists() and not PORT_IMAGE.exists() and not entries:
            return False
        # through EmulationStation first: it would write the entry back with its play count
        with contextlib.suppress(OSError):
            body = f"<gameList><game><path>{PORT}</path></game></gameList>".encode()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            opener.open("http://127.0.0.1:1234/removegames/ports", data=body, timeout=3).close()
        PORT.unlink(missing_ok=True)
        PORT_IMAGE.unlink(missing_ok=True)
        if not entries:
            return True
        for entry in entries:
            root.remove(entry)
    write_gamelist(root, path)
    return True


def relink():
    """The F1 entries, icons and so on for what is installed now."""
    now = links()
    for path, name in LINKS.items():
        old = ROOT / path
        if path not in now and old.is_symlink() and os.readlink(old) == str(HOME / name):
            old.unlink()
    make_links({ROOT / path: name for path, name in now.items()})


def link():
    if BIGGER.is_file():
        write_es_files()
        return 0
    content.make_folders()
    relink()
    # the KytyPS5 add-on may have come or gone
    write_es_files()
    with contextlib.suppress(OSError):
        write_port(in_es_menu())
    for game in converted_games():
        # the shared libraries moved together with the add-on
        if (game / "libs").is_symlink() and os.readlink(game / "libs") != str(RUNTIME / "libs"):
            attach_libraries(game)
    # the rest can take a while, and must not hold up the boot
    subprocess.Popen([sys.executable, str(HOME / "anyps5.py"), "maintain"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


def set_game_name(game_dir, name):
    """The game's name in the game list."""
    with gamelist_lock():
        add_to_gamelist(game_dir, name)
        path = ROMS / "gamelist.xml"
        root = ET.parse(path).getroot()
        key = f"./{game_dir.relative_to(ROMS)}"
        for entry in root.findall("game"):
            if entry.findtext("path") == key:
                item = entry.find("name")
                if item is None:
                    item = ET.SubElement(entry, "name")
                item.text = name
        write_gamelist(root)


def rename_converted():
    """Gives older converted games their "Title [ID] AnyPS5.ps5" name, once: a folder the user renames afterwards
    keeps its name. Artwork, saves and options go with them. For games from before converted games had a name of
    their own, an emulator chosen for the old name stays with it, so the converted game starts in AnyPS5.
    Returns whether anything was renamed."""
    renamed, whole = {}, set()
    for game in converted_games():
        details = game / "anyps5-addon.json"
        try:
            info = json.loads(details.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(info, dict) or info.get("naming", 0) >= NAMING:
            continue
        target = game
        if game.name.lower().endswith(DOTTED_SUFFIX):
            target = game.with_name(game.name[:-len(DOTTED_SUFFIX)] + CONVERTED_SUFFIX)
        elif not info.get("naming") and not game.name.lower().endswith(CONVERTED_SUFFIX.lower()):
            target = game.with_name(game.name[:-len(".ps5")] + CONVERTED_SUFFIX)
        if target != game:
            if os.path.lexists(target):
                continue
            try:
                game.rename(target)
            except OSError:
                continue
            renamed[game.name] = target.name
            if info.get("naming"):
                # it already was the converted game's own entry, emulator choice included
                whole.add(game.name)
        with contextlib.suppress(OSError):
            (target / "anyps5-addon.json").write_text(json.dumps({**info, "naming": NAMING}, ensure_ascii=False,
                                                                 indent=1) + "\n", encoding="utf-8")
    if not renamed:
        return False
    with gamelist_lock():
        path = ROMS / "gamelist.xml"
        if path.is_file() and path.stat().st_size:
            root = ET.parse(path).getroot()
            for entry in root.findall("game"):
                for item in entry:
                    for old, new in renamed.items():
                        if item.text and (item.text == f"./{old}" or item.text.startswith(f"./{old}/")):
                            item.text = f"./{new}" + item.text[len(f"./{old}"):]
                if entry.findtext("path") in {f"./{new}" for new in renamed.values()}:
                    name = entry.find("name")
                    if name is not None and name.text and not name.text.endswith("(AnyPS5)"):
                        name.text += " (AnyPS5)"
            write_gamelist(root)
    if BATOCERA_CONF.is_file():
        lines = BATOCERA_CONF.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        for index, line in enumerate(lines):
            for old, new in renamed.items():
                prefix = f'ps5["{old}"].'
                if line.startswith(prefix) and (old in whole
                                                or not line.startswith((prefix + "emulator=", prefix + "core="))):
                    lines[index] = f'ps5["{new}"].' + line[len(prefix):]
        BATOCERA_CONF.write_text("".join(lines), encoding="utf-8")
    return True


def maintain():
    """Background work at boot: new game folders, the chosen theme artwork, then AnyPS5 updates."""
    with open(HOME / ".maintain", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        try:
            changed = tidy_games()
        except (OSError, ValueError, ET.ParseError):
            changed = False
        added = add_artwork()
        if changed or sum(added.values()) and all_games():
            # EmulationStation may have loaded the games and the theme before this
            for _ in range(60):
                if refresh_game_list():
                    break
                time.sleep(2)
        if not managed_by() and read_conf().get("AUTO_UPDATE", "yes").lower() not in ("0", "no", "off", "false"):
            auto_update()
    return 0


def unlink():
    for path, name in [*LINKS.items(), *links().items()]:
        target = ROOT / path
        if target.is_symlink() and os.readlink(target) == str(HOME / name):
            target.unlink()
    return 0


def linked():
    return all((ROOT / path).is_symlink() and os.readlink(ROOT / path) == str(HOME / name)
               for path, name in links().items())


# ---------------------------------------------------------------------- setup

# ------------------------------------------------------------ sending a log

# The relay that turns a sent log into an issue on the repository (relay/ in the repository). LOG_RELAY in
# anyps5.conf overrides it.
LOG_RELAY = "https://ps5bato-log-relay.rmachnowski2000.workers.dev/"
# with how much of each is sent, from its end
SENT_LOGS = (("anyps5.log", 30000), ("anyps5-convert.log", 5000), ("anyps5-update.log", 5000))


def log_relay():
    return read_conf().get("LOG_RELAY", LOG_RELAY).strip()


# the add-on's own artwork and its ScreenScraper developer ID come through the same relay as the logs
with contextlib.suppress(OSError, ValueError):
    scraper.RELAY = log_relay()


def hide_private(text):
    """Blanks logins and other personal details, as a sent log is public."""
    settings = scraper_settings()
    for key in ("SS_DEVID", "SS_DEVPASSWORD", "SS_USER", "SS_PASSWORD", "IGDB_ID", "IGDB_SECRET", "TGDB_KEY",
                "SGDB_KEY", "RAWG_KEY", "GB_KEY", "MOBY_KEY"):
        value = settings.get(key)
        if value and len(value) >= 3:
            text = text.replace(value, "[hidden]")
    text = re.sub(r"\b(?!127\.0\.0\.1\b)(?:\d{1,3}\.){3}\d{1,3}\b", "[address]", text)
    text = re.sub(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b", "[address]", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", text)
    return re.sub(r"(?i)((?:token|password|passwd|secret|apikey|api_key|key)\s*[=:]\s*)\S+", r"\1[hidden]", text)


def tail(path, limit):
    with open(path, "rb") as file:
        file.seek(max(0, path.stat().st_size - limit))
        text = file.read().decode("utf-8", "replace")
    return text if path.stat().st_size <= limit else "[earlier lines left out]\n" + text.split("\n", 1)[-1]


def log_report():
    """What a sent log holds: {"system": text, "logs": [{"name", "text"}]}, with private details blanked."""
    lines = []
    with contextlib.suppress(OSError):
        lines.append("Batocera " + (ROOT / "usr/share/batocera/batocera.version").read_text().strip())
    with contextlib.suppress(OSError):
        model = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text())
        if model:
            lines.append("CPU " + model.group(1).strip())
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        graphics = subprocess.run(["lspci", "-mm"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                  timeout=10).stdout
        lines += ["Graphics " + line.split('" "', 2)[-1].strip('"') for line in graphics.splitlines()
                  if '"VGA' in line or '"3D' in line or '"Display' in line]
    with contextlib.suppress(OSError):
        lines.append("AnyPS5 on Batocera " + (HOME / ".commit").read_text().strip()[:12])
    lines.append(f"AnyPS5 {runtime_version() or 'not installed'} ({channel()})")
    lines += [f"[{level}] {text}" for level, text in check_system()]
    logs = []
    for name, size in SENT_LOGS:
        with contextlib.suppress(OSError):
            if (LOGS / name).is_file():
                logs.append({"name": name, "text": hide_private(tail(LOGS / name, size))})
    return {"system": hide_private("\n".join(lines)), "logs": logs}


def send_log(summary, what, report):
    """Sends a log to the relay. Returns the issue's (number, address)."""
    relay = log_relay()
    if not relay.startswith("https://"):
        raise AddonError("Sending logs is not set up yet.")
    body = json.dumps({"summary": summary, "what": hide_private(what), **report}).encode()
    request = urllib.request.Request(relay, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-PS5-Batocera": "log-1", "User-Agent": "anyps5-batocera"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        try:
            message = json.load(error).get("error")
        except (ValueError, OSError, AttributeError):
            message = None
        raise AddonError(message or f"The log was not taken (error {error.code}).") from None
    except (OSError, ValueError):
        raise AddonError("The log could not be sent. Check the internet connection.") from None
    return answer.get("number"), answer.get("url", "")


def check_system():
    """[(level, text)] with level ok, warn or bad."""
    results = []
    major = batocera_major()
    if major is not None:
        results.append(("ok", f"Batocera {major}") if major >= ANYPS5_MIN_BATOCERA else
                       ("warn", f"Batocera {major}: AnyPS5 needs Batocera {ANYPS5_MIN_BATOCERA} or newer, so only "
                                "the artwork scraper is here"))
    if KYTY.is_file():
        results.append(("ok", "The KytyPS5 add-on is installed: it plays games that are not converted"))
    machine = os.uname().machine
    results.append(("ok" if machine == "x86_64" else "bad", f"CPU type: {machine}"))
    if machine == "x86_64":
        vendor, flags = cpu_info()
        missing = [flag for flag in CPU_FLAGS if flag not in flags]
        results.append(("bad", "CPU is missing: " + ", ".join(missing)) if missing
                       else ("ok", "CPU has AVX2 and the other instructions games use"))
        if vendor != "AuthenticAMD":
            results.append(("warn", "Intel CPU: games are converted with --to-intel, and some will not run"))
    try:
        version = os.confstr("CS_GNU_LIBC_VERSION").split()[-1]
        good = tuple(map(int, version.split(".")[:2])) >= (2, 38)
        hint = "" if good else ", 2.38 is needed: update Batocera"
        results.append(("ok" if good else "bad", f"glibc {version}{hint}"))
    except (AttributeError, ValueError, OSError):
        results.append(("warn", "glibc version unknown"))
    folders = [ROOT / p for p in ("usr/lib", "usr/lib64", "lib", "usr/lib/x86_64-linux-gnu")]
    stdcxx = next((d / "libstdc++.so.6" for d in folders if (d / "libstdc++.so.6").exists()), None)
    if stdcxx is None:
        results.append(("warn", "C++ library not found"))
    else:
        good = b"GLIBCXX_3.4.31\0" in stdcxx.read_bytes()
        results.append(("ok", "C++ library is recent enough") if good
                       else ("bad", "C++ library is too old: update Batocera"))
    vulkan = any((d / "libvulkan.so.1").exists() for d in folders)
    results.append(("ok", "Vulkan is present") if vulkan else ("bad", "Vulkan (libvulkan.so.1) is missing"))
    if not Path("/dev/udmabuf").exists():
        results.append(("warn", "/dev/udmabuf is missing: AnyPS5 games on AMD and Intel graphics may be slower "
                                 "or fail. Batocera 45 butterfly has it; this add-on cannot add it (not needed with NVIDIA)"))
    return results


def download(url, target, report):
    report.message(f"Downloading {target.name}")
    command = ["curl", "-fL", "--retry", "3", "--connect-timeout", "20", "-sS", "-o", str(target), url]
    process = subprocess.Popen(command, stderr=subprocess.PIPE)
    try:
        while process.poll() is None:
            report.check()
            time.sleep(0.2)
    except BaseException:
        process.kill()
        process.wait()
        raise
    if process.returncode:
        raise AddonError(f"Download failed: {process.stderr.read().decode(errors='replace').strip()}")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def ask_github(url, repo):
    request = urllib.request.Request(url, headers={"User-Agent": "anyps5-batocera"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except (OSError, ValueError) as error:
        raise AddonError(f"Could not ask GitHub for the latest release of {repo}: {error}") from error


def latest_anyps5():
    """The newest AnyPS5 of the chosen channel: an official release, or a nightly build."""
    if channel() == "stable":
        return latest_release()
    found = []
    for release in ask_github(f"https://api.github.com/repos/{NIGHTLY_REPO}/releases?per_page=30", NIGHTLY_REPO):
        build = NIGHTLY.fullmatch(release.get("tag_name") or "")
        if build and not release.get("draft"):
            found.append((build.group(1), release))
    if not found:
        raise AddonError("No nightly build of AnyPS5 has been published yet.")
    newest = max(found, key=lambda item: item[0])[1]
    return newest["tag_name"], {a.get("name"): (a.get("digest") or "").removeprefix("sha256:")
                                for a in newest.get("assets", [])}


def is_newer(version, current):
    """Changing channel always counts; within one, only a later build does."""
    new, old = NIGHTLY.fullmatch(version), NIGHTLY.fullmatch(current)
    if bool(new) != bool(old):
        return True
    return new.group(1) > old.group(1) if new else version_key(version) > version_key(current)


def ask_quickly(urls, record):
    """{url: body} for GitHub addresses, asked together. Each answer is remembered with its ETag, and GitHub does
    not count a request whose answer has not changed against its limit, so this can run every time the window
    opens. A request that fails gives the remembered answer."""
    try:
        saved = json.loads(record.read_text())
        saved = saved if isinstance(saved.get("answers"), dict) else {"answers": {}}
    except (OSError, ValueError, AttributeError):
        saved = {"answers": {}}
    answers = saved["answers"]
    found = {}

    def ask(url, accept):
        old = answers.get(url) or {}
        headers = {"User-Agent": "anyps5-batocera", "Accept": accept}
        if old.get("etag"):
            headers["If-None-Match"] = old["etag"]
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as response:
                body = response.read(2 * 1024 * 1024).decode("utf-8", "replace")
                answers[url] = {"etag": response.headers.get("ETag", ""), "body": body}
                found[url] = body
        except urllib.error.HTTPError as error:
            if error.code == 304 and "body" in old:
                found[url] = old["body"]
            elif "body" in old:
                found[url] = old["body"]
        except OSError:
            if "body" in old:
                found[url] = old["body"]

    threads = [threading.Thread(target=ask, args=item, daemon=True) for item in urls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=8)
    with contextlib.suppress(OSError):
        temporary = record.with_suffix(".new")
        temporary.write_text(json.dumps({"answers": {url: answers[url] for url, _ in urls if url in answers}}))
        os.replace(temporary, record)
    return found


def latest_versions():
    """The newest add-on commit and AnyPS5 version, asked every time."""
    commit_url = f"https://api.github.com/repos/{ADDON_REPO}/commits/main"
    nightly_url = f"https://api.github.com/repos/{NIGHTLY_REPO}/releases?per_page=30"
    anyps5_url = LATEST_API.format(REPO) if channel() == "stable" else nightly_url
    found = ask_quickly([(commit_url, "application/vnd.github.sha"), (anyps5_url, "application/vnd.github+json")],
                        HOME / ".update-check.json")
    latest = {}
    commit = (found.get(commit_url) or "").strip()
    if re.fullmatch(r"[0-9a-f]{40}", commit):
        latest["addon"] = commit
    with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
        answer = json.loads(found[anyps5_url])
        if channel() == "stable":
            latest["anyps5"] = answer["tag_name"]
        else:
            builds = [NIGHTLY.fullmatch(r.get("tag_name") or "") for r in answer if not r.get("draft")]
            latest["anyps5"] = max((b for b in builds if b), key=lambda b: b.group(1)).group(0)
    return latest


def available_updates():
    """Names of what has a newer version than the one installed."""
    latest, names = latest_versions(), []
    try:
        installed_commit = (HOME / ".commit").read_text().strip()
    except OSError:
        installed_commit = ""
    if installed_commit and latest.get("addon") and latest["addon"] != installed_commit:
        names.append("AnyPS5 on Batocera")
    current = runtime_version()
    with contextlib.suppress(AttributeError, TypeError, ValueError):
        if current and latest.get("anyps5") and is_newer(latest["anyps5"], current):
            names.append("AnyPS5")
    return names


def latest_release(repo=REPO):
    data = ask_github(LATEST_API.format(repo), repo)
    version = data.get("tag_name", "")
    if not re.fullmatch(r"[0-9A-Za-z._-]+", version):
        raise AddonError(f"GitHub returned no usable release of {repo}.")
    digests = {a.get("name"): (a.get("digest") or "").removeprefix("sha256:") for a in data.get("assets", [])}
    return version, digests


def check_runtime(folder, version):
    """Refuses a release this Batocera is too old for. Some releases were built for newer systems."""
    code = subprocess.run([str(folder / "relinker"), "--version"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, check=False).returncode
    if code != 0:
        raise AddonError(f"The AnyPS5 {version} converter does not run on this computer.")
    check_glibc((folder / "libs").glob("*.prx"), f"AnyPS5 {version}")
    check_cxx([folder / "relinker", *(folder / "libs").glob("*.prx")], f"AnyPS5 {version}")


def check_glibc(files, name):
    needed = 0
    for path in files:
        for minor in re.findall(rb"\0GLIBC_2\.(\d+)(?=\0)", path.read_bytes()):
            needed = max(needed, int(minor))
    have = os.confstr("CS_GNU_LIBC_VERSION").split()[-1]
    if needed > int(have.split(".")[1]):
        raise AddonError(f"{name} needs glibc 2.{needed} and this Batocera has {have}, "
                         "so it was not installed. Update Batocera to use it.")


def system_cxx():
    """The newest GLIBCXX_3.4.N this Batocera's C++ library has, or None when it cannot be found."""
    for folder in ("usr/lib", "usr/lib64", "lib", "usr/lib/x86_64-linux-gnu"):
        library = ROOT / folder / "libstdc++.so.6"
        if library.exists():
            found = [int(n) for n in re.findall(rb"\0GLIBCXX_3\.4\.(\d+)(?=\0)", library.read_bytes())]
            return max(found, default=None)
    return None


def check_cxx(files, name):
    """Refuses a build that needs a newer C++ library than this Batocera has, as check_glibc does for glibc."""
    needed = 0
    for path in files:
        with contextlib.suppress(OSError):
            for minor in re.findall(rb"\0GLIBCXX_3\.4\.(\d+)(?=\0)", path.read_bytes()):
                needed = max(needed, int(minor))
    have = system_cxx()
    if needed and have is not None and needed > have:
        raise AddonError(f"{name} needs a newer C++ library (GLIBCXX_3.4.{needed}) than this Batocera has "
                         f"(GLIBCXX_3.4.{have}), so it was not installed and the current AnyPS5 is kept. "
                         "Update Batocera to use it.")


def reconvert_all(log):
    for game in converted_games():
        try:
            convert(game)
            log(f"converted again: {game.name}")
        except (AddonError, OSError) as error:
            log(f"kept as it was: {game.name}: {error}")


def auto_update():
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / "anyps5-update.log"
    if path.is_file() and path.stat().st_size > 200_000:
        path.unlink()

    def log(text):
        with open(path, "a", encoding="utf-8") as file:
            file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")

    auto_update_anyps5(log)


def auto_update_anyps5(log):
    if not anyps5_supported():
        return
    for attempt in range(10):
        try:
            version, digests = latest_anyps5()
            break
        except AddonError as error:
            problem = error
            time.sleep(0 if attempt == 9 else 30)
    else:
        log(str(problem))
        return
    if not runtime_version() or not is_newer(version, runtime_version()):
        return
    if SKIPPED.is_file() and SKIPPED.read_text().strip() == version:
        return
    before = runtime_version()
    try:
        setup(True, report=Quiet(), release=(version, digests))
    except (AddonError, OSError, tarfile.TarError) as error:
        log(f"{version} not installed: {error}")
        if "glibc" in str(error):
            SKIPPED.write_text(version + "\n")
        return
    log(f"AnyPS5 updated from {before} to {version}")
    reconvert_all(log)


class Quiet(Report):
    def message(self, text):
        pass


def version_key(version):
    return [int(part) for part in re.findall(r"\d+", version)]


def rollback():
    """Swaps back to the previous AnyPS5 and keeps automatic updates away from the one that was left."""
    if not (PREVIOUS / "VERSION").is_file():
        raise AddonError("There is no earlier AnyPS5 version to go back to.")
    with in_use(exclusive=True):
        SKIPPED.write_text(runtime_version() + "\n")
        swap = HOME / "runtime.swap"
        os.rename(RUNTIME, swap)
        os.rename(PREVIOUS, RUNTIME)
        os.rename(swap, PREVIOUS)
    return runtime_version()


def setup_unwrap(report):
    tool = HOME / "unwrap_self.py"
    if tool.is_file() and sha256(tool) == UNWRAP_SHA256:
        return
    HOME.mkdir(parents=True, exist_ok=True)
    fresh = HOME / "unwrap_self.py.new"
    try:
        download(UNWRAP_URL, fresh, report)
        if sha256(fresh) != UNWRAP_SHA256:
            raise AddonError("unwrap_self.py does not match its known checksum, so it was not installed.")
        os.replace(fresh, tool)
    finally:
        fresh.unlink(missing_ok=True)


def setup(update=False, report=None, local=None, release=None):
    """Installs the official AnyPS5 converter and Linux libraries. Returns (version, changed)."""
    report = report or Report()
    if not anyps5_supported():
        raise AddonError(f"not installed: it needs Batocera {ANYPS5_MIN_BATOCERA} or newer, "
                         f"and this is Batocera {batocera_major()}.")
    setup_unwrap(report)
    version, digests = release or (latest_anyps5() if update else (PINNED, PINNED_SHA256))
    if runtime_version() == version or (not update and runtime_version()):
        return runtime_version(), False
    names = (f"relinker-{version}", f"prx-linux-{version}.tar.gz")
    missing = [name for name in names if not re.fullmatch(r"[0-9a-f]{64}", digests.get(name) or "")]
    if missing:
        raise AddonError(f"AnyPS5 {version} has no checksum for {', '.join(missing)}, so it was not installed.")
    HOME.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(HOME).free < 1024 ** 3:
        raise AddonError("At least 1 GB of free space is needed to install AnyPS5.")
    work = Path(tempfile.mkdtemp(prefix=".setup-", dir=HOME))
    try:
        for name in names:
            if local and (Path(local) / name).is_file():
                report.message(f"Using {name} from the installer folder")
                shutil.copyfile(Path(local) / name, work / name)
            else:
                source = NIGHTLY_REPO if NIGHTLY.fullmatch(version) else REPO
                download(f"https://github.com/{source}/releases/download/{version}/{name}", work / name, report)
            if sha256(work / name) != digests[name]:
                raise AddonError(f"{name} does not match its published checksum, so it was not installed.")
        report.message("Unpacking the libraries")
        fresh = work / "runtime"
        fresh.mkdir()
        with tarfile.open(work / names[1]) as archive:
            archive.extractall(fresh, filter="data")
        shutil.move(work / names[0], fresh / "relinker")
        os.chmod(fresh / "relinker", 0o755)
        if not (fresh / "libs/libkernel.prx").is_file():
            raise AddonError("The AnyPS5 library archive has an unexpected layout.")
        (fresh / "VERSION").write_text(version + "\n")
        check_runtime(fresh, version)
        with in_use(exclusive=True):
            if PREVIOUS.exists():
                os.rename(PREVIOUS, work / "old")
            if RUNTIME.exists():
                os.rename(RUNTIME, PREVIOUS)
            os.rename(fresh, RUNTIME)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return version, True


def main(arguments):
    command, rest = (arguments[0], arguments[1:]) if arguments else ("", [])
    try:
        if command in ("convert", "reconvert") and len(rest) == 1:
            final, _, warnings = convert(rest[0])
            for warning in warnings:
                print("Warning:", warning)
            print(f"Done: {final}")
            refresh_game_list()
            return 0
        if command == "scrape":
            games = [Path(p).absolute() for p in rest] or sorted(all_games())
            lines, problems = scrape(games)
            print("\n".join(lines + [f"{site}: {problem}" for site, problem in problems.items()]))
            refresh_game_list()
            return 0
        if command == "launch":
            return launch(rest)
        if command == "run" and (os.environ.get("ANYPS5_OPTIONS") or len(rest) == 1):
            return run_for_batocera(*rest[:1])
        if command == "stop":
            return stop()
        if command == "setup":
            local = rest[rest.index("--local") + 1] if "--local" in rest else None
            try:
                version, changed = setup("--update" in rest, local=local)
                print(f"AnyPS5 {version} " + ("installed" if changed else "is already installed"))
            except AddonError as error:
                # the rest of the add-on are still set up
                print(f"[warn] AnyPS5: {error}")
            write_es_files()
            return 0
        if command == "link":
            return link()
        if command == "maintain":
            return maintain()
        if command == "menu":
            if write_port(rest != ["--remove"] and in_es_menu()):
                refresh_game_list()
            return 0
        if command == "tidy":
            if untidy_games() if rest == ["--remove"] else tidy_games():
                refresh_game_list()
            return 0
        if command == "artwork":
            if rest == ["--remove"]:
                remove_artwork()
            else:
                for name, count in add_artwork().items():
                    print(f"{name}: " + (f"{count} PS5 files added" if count else "nothing to add"))
            return 0
        if command == "rollback":
            print(f"Back to AnyPS5 {rollback()}")
            return 0
        if command == "unlink":
            return unlink()
        if command == "status":
            print("started" if linked() else "stopped")
            return 0
        if command == "check":
            results = check_system()
            for level, text in results:
                print(f"[{level:^4}] {text}")
            return 1 if any(level == "bad" for level, _ in results) else 0
    except AddonError as error:
        print(error, file=sys.stderr)
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main(sys.argv[1:]))
