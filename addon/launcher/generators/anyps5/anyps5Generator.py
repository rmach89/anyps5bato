# The PS5 add-on as an emulator for emulatorlauncher (Batocera 43 and older).
# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path

from ... import Command
from ..Generator import Generator


# launch sets this; it is not there when the KytyPS5 add-on's command started Batocera's launcher
SCRIPT = os.environ.get("ANYPS5_SCRIPT") or str(Path(__file__).resolve().parents[3] / "anyps5.py")


class Anyps5Generator(Generator):

    def getHotkeysContext(self):
        return {"name": "anyps5", "keys": {"exit": os.environ.get("ANYPS5_STOP") or f"python3 {SCRIPT} stop"}}

    def generate(self, system, rom, playersControllers, *_):
        environment = {}
        try:
            from configgen.controller import generate_sdl_game_controller_config
            environment["SDL_GAMECONTROLLERCONFIG"] = generate_sdl_game_controller_config(playersControllers)
        except Exception:
            # this version has another function for it; the add-on then makes the mappings itself
            pass
        return Command.Command(array=["python3", SCRIPT, "run", str(rom)], env=environment)

    def supportsInternalBezels(self):
        # PS5 games fill the screen
        return True

    def getInGameRatio(self, *_):
        return 16 / 9
