# The PS5 system and AnyPS5's options, as EmulationStation and batocera.conf have them.
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import os
from pathlib import Path
from xml.sax.saxutils import quoteattr

import power

ON_OFF = (("On", "1"), ("Off", "0"))
# key -> (submenu, name, description, choices). batocera.conf has them with anyps5_ in front.
ANYPS5_OPTIONS = {
    "upscale": ("GRAPHICS", "FSR UPSCALING", "Sharper picture when the game renders below screen size.",
                (("On", "fsr"),)),
    "sharpness": ("GRAPHICS", "FSR SHARPNESS", "Only with FSR upscaling.",
                  (("Sharpest", "0.0"), ("Default", "0.2"), ("Softer", "1.0"), ("Softest", "2.0"))),
    "aspect": ("DISPLAY", "ASPECT RATIO", "Keep the picture's shape or fill the screen.",
               (("Keep", "keep"), ("Stretch", "stretch"))),
    "present_mode": ("DISPLAY", "PRESENT MODE", "How frames reach the screen. Automatic waits for the display.",
                     (("Latest ready", "fifo_latest_ready"), ("Mailbox (low latency)", "mailbox"),
                      ("Immediate (may tear)", "immediate"))),
    "fps_limit": ("DISPLAY", "FRAME RATE LIMIT", "Highest frame rate to show.",
                  (("30", "30"), ("40", "40"), ("60", "60"), ("120", "120"))),
    "overlay": ("DISPLAY", "PERFORMANCE OVERLAY", "Show frame rate and timings.",
                (("Simple", "1"), ("Detailed", "2"), ("Off", "0"))),
    "mimalloc": ("EMULATION", "FAST MEMORY ALLOCATOR", "Can be faster, but uses more memory.", ON_OFF),
    "rumble": ("CONTROLS", "VIBRATION STRENGTH", "How strongly the controller vibrates.",
               (("Off", "0"), ("25%", "25"), ("50%", "50"), ("75%", "75"), ("100%", "100"))),
}
ANYPS5_VARIABLES = {"upscale": "ANYPS5_UPSCALE", "sharpness": "ANYPS5_FSR_SHARPNESS", "aspect": "ANYPS5_ASPECT",
                    "present_mode": "ANYPS5_PRESENT_MODE", "fps_limit": "ANYPS5_FPS_LIMIT",
                    "overlay": "ANYPS5_OVERLAY", "mimalloc": "APS5_MIMALLOC", "rumble": "ANYPS5_RUMBLE"}
# what EmulationStation lists: our own type, then the ones of SBUA's and BUA's KytyPS5 add-on
PROGRAMS = (".elf", ".bin", ".self")
EXTENSIONS = (".ps5", *PROGRAMS, ".json")


def read_shared(path):
    """The settings for all of Batocera from batocera.conf."""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if Path(path).is_file() else []
    pairs = (line.split("=", 1) for line in lines if line.startswith(("global.", "system.cpu.")) and "=" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def conf_name(rom):
    """How batocera.conf writes a game's name."""
    return os.path.basename(str(rom).rstrip("/")).replace("=", "").replace("#", "")


def read_game(path, system, rom):
    """Only the settings made for this one game in batocera.conf."""
    prefix = f'{system}["{conf_name(rom)}"].'
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if Path(path).is_file() else []
    pairs = (line[len(prefix):].split("=", 1) for line in lines if line.startswith(prefix) and "=" in line[len(prefix):])
    return {key.strip(): value.strip() for key, value in pairs}


def read_all(path, system, rom):
    """Everything in batocera.conf for a game: the system's values, then the game's own on top."""
    prefixes = (f"{system}.", f'{system}["{conf_name(rom)}"].')
    layers = ({}, {})
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if Path(path).is_file() else []:
        for layer, prefix in zip(layers, prefixes):
            if line.startswith(prefix) and "=" in line[len(prefix):]:
                key, value = line[len(prefix):].split("=", 1)
                layer[key.strip()] = value.strip()
    return {**layers[0], **layers[1]}


def read_settings(path, system, rom):
    """AnyPS5's own options from batocera.conf, without values it does not know."""
    merged = read_all(path, system, rom)
    options = {name: merged.get(f"anyps5_{name}", "") for name in ANYPS5_OPTIONS}
    return {name: value for name, value in options.items() if value in {choice for _, choice in ANYPS5_OPTIONS[name][3]}}


def features_xml():
    """es_features_anyps5.cfg: what EmulationStation shows for AnyPS5 under Advanced Game Options."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<features>", '  <emulator name="anyps5">']
    # Batocera's own options; power.py applies them
    lines += [f'    <sharedFeature value="{name}"/>' for name in power.NAMES]
    for name, (submenu, title, description, choices) in ANYPS5_OPTIONS.items():
        lines.append(f"    <feature name={quoteattr(title)} submenu={quoteattr(submenu)} "
                     f'value="anyps5_{name}" description={quoteattr(description)}>')
        lines += [f"      <choice name={quoteattr(label)} value={quoteattr(value)}/>" for label, value in choices]
        lines.append("    </feature>")
    return "\n".join([*lines, "  </emulator>", "</features>"]) + "\n"


def systems_xml(kyty=False):
    """The PS5 system for EmulationStation. kyty: the KytyPS5 add-on is installed, so EmulationStation offers it too."""
    cores = "\n".join(
        f'''      <emulator name="{name}">
        <cores>
          <core{' default="true"' if name == "anyps5" else ""}>{name}</core>
        </cores>
      </emulator>''' for name in (("anyps5", "kyty") if kyty else ("anyps5",)))
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<systemList>
  <system>
    <fullname>PlayStation 5</fullname>
    <name>ps5</name>
    <manufacturer>Sony</manufacturer>
    <release>2020</release>
    <hardware>console</hardware>
    <path>/userdata/roms/ps5</path>
    <extension>{" ".join(EXTENSIONS)}</extension>
    <command>python3 /userdata/system/add-ons/anyps5bato/anyps5.py launch %CONTROLLERSCONFIG% -system %SYSTEM% -rom %ROM% -gameinfoxml %GAMEINFOXML% -systemname %SYSTEMNAME% -emulator %EMULATOR%</command>
    <platform>ps5</platform>
    <theme>ps5</theme>
    <emulators>
{cores}
    </emulators>
  </system>
</systemList>
'''
