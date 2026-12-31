# The PS5 add-on as an emulator for batocera-launch (Batocera 44 and newer).
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import os
from pathlib import Path

from batocera_common.dataclasses import cached_dataclass, cached_property
from batocera_launch import Command, Emulator


# launch sets this; it is not there when the KytyPS5 add-on's command started Batocera's launcher
SCRIPT = os.environ.get("ANYPS5_SCRIPT") or str(Path(__file__).resolve().parent.parent / "anyps5.py")


@cached_dataclass
class AnyPS5(Emulator):
    needs_sdl_game_controller_config = True

    @cached_property
    def hotkeygen_context(self):
        return {"name": "anyps5", "keys": {"exit": os.environ.get("ANYPS5_STOP") or f"python3 {SCRIPT} stop"}}

    @property
    def handles_bezels(self):
        # PS5 games fill the screen
        return True

    @cached_property
    def in_game_ratio(self):
        return 16 / 9

    async def configure(self):
        return Command(["python3", SCRIPT, "run", str(self.rom)])
