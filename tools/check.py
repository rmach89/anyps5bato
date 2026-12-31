#!/usr/bin/env python3
# Quick checks before anything is published. SPDX-License-Identifier: GPL-2.0-or-later
"""tools/check.py: converts and starts a stand-in game in a scratch folder, and looks for left-over emulator parts."""
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True


def main():
    left = [f"{path.relative_to(HERE)}: {word}" for path in sorted((HERE / "addon").rglob("*"))
            if path.is_file() and b"\0" not in (data := path.read_bytes())
            for word in set(re.findall(r"kytyplus|sharpemu|kyty_settings|EMULATORS_DIR", data.decode(), re.I))]
    assert not left, f"emulator parts: {left}"
    subprocess.run([sys.executable, "-m", "pyflakes", *map(str, (HERE / "addon").glob("*.py")),
                    str(HERE / "addon/anyps5-converter")], check=True)
    subprocess.run(["bash", "-n", str(HERE / "install.sh")], check=True)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder, "root")
        user = Path(folder, "userdata")
        home = user / "system/add-ons/anyps5bato"
        home.parent.mkdir(parents=True)
        subprocess.run(["cp", "-r", str(HERE / "addon"), str(home)], check=True)
        (user / "system/configs/emulationstation").mkdir(parents=True)
        (user / "system/batocera.conf").write_text("ps5.anyps5_upscale=fsr\n")
        (root / "usr/share/batocera").mkdir(parents=True)
        (root / "usr/share/batocera/batocera.version").write_text("44\n")
        libs = home / "runtime/libs"
        libs.mkdir(parents=True)
        (libs / "libkernel.prx").write_text("x")
        (home / "runtime/VERSION").write_text("v0.1.6\n")
        (home / "unwrap_self.py").write_text("")
        ran = Path(folder, "ran")
        relinker = home / "runtime/relinker"
        relinker.write_text('#!/bin/bash\nout="${@: -1}"\n'
                            f'printf \'#!/bin/bash\\necho "$ANYPS5_UPSCALE" >"{ran}"\\n\' >"$out"\n')
        relinker.chmod(0o755)
        game = user / "roms/ps5/Some Game"
        (game / "sce_sys").mkdir(parents=True)
        (game / "eboot.bin").write_bytes(b"\x7fELF\2\1\1" + bytes(200))
        (game / "sce_sys/param.json").write_text(json.dumps({"titleId": "PPSA00001", "localizedParameters": {
            "defaultLanguage": "en-US", "en-US": {"titleName": "Some Game"}}}))
        os.environ.update(ANYPS5_USERDATA=str(user), ANYPS5_ROOT=str(root), ANYPS5_RUN=str(Path(folder, "run.json")))
        sys.path.insert(0, str(home))
        import anyps5
        import content
        final = anyps5.convert(game)[0]
        anyps5.tidy_games()
        anyps5.set_conf("BATOCERA_LAUNCHER", "no")
        assert anyps5.write_es_files() and not anyps5.write_es_files()
        names = sorted(path.name for path in anyps5.ES_CONFIG.iterdir())
        assert names == ["es_features_anyps5.cfg", "es_systems_anyps5.cfg"], names
        assert [e.get("name") for e in ET.parse(anyps5.ES_CONFIG / names[1]).iter("emulator")] == ["anyps5"]
        # os.environ is what the game gets
        assert anyps5.launch(["-system", "ps5", "-rom", str(final)]) == 0
        assert ran.read_text() == "fsr\n"
        assert anyps5.launch(["-system", "ps5", "-rom", str(game)]) == 250
        update = content.UPDATES / "u"
        subprocess.run(["mkdir", "-p", str(update.parent)], check=True)
        subprocess.run(["cp", "-r", str(game), str(update)], check=True)
        param = json.loads((update / "sce_sys/param.json").read_text())
        (update / "sce_sys/param.json").write_text(json.dumps({**param, "contentVersion": "01.020.000",
                                                               "applicationCategoryType": 0}))
        done, problems = anyps5.add_content([step for _, step in anyps5.content_plan()])
        assert len(done) == 1 and not problems, (done, problems)
        # beside the KytyPS5 add-on: its own file stays as it is
        theirs = anyps5.ES_CONFIG / "es_systems_ps5.cfg"
        theirs.write_text("theirs")
        anyps5.KYTY.parent.mkdir(parents=True)
        anyps5.KYTY.write_text("")
        anyps5.write_es_files()
        assert theirs.read_text() == "theirs" and (anyps5.ES_CONFIG / anyps5.ES_SYSTEM_BESIDE_KYTY).is_file()
        assert f'ps5["{final.name}"].emulator=anyps5' in anyps5.BATOCERA_CONF.read_text()
        # the entry under Ports, beside someone else's
        ports = anyps5.PORTS
        ports.mkdir(parents=True)
        (ports / "gamelist.xml").write_text("<gameList><game><path>./Other.sh</path><name>Other</name></game>"
                                            f"<game><path>./{anyps5.OLD_PORT}</path></game></gameList>")
        (ports / anyps5.OLD_PORT).write_text("")
        assert anyps5.write_port(True) and not anyps5.write_port(True)
        games = ET.parse(ports / "gamelist.xml").getroot()
        assert [game.findtext("name") for game in games] == ["Other", "AnyPs5 Converter and Scraper"]
        assert os.access(anyps5.PORT, os.X_OK) and anyps5.PORT_IMAGE.is_file()
        assert not (ports / anyps5.OLD_PORT).exists()
        assert anyps5.write_port(False) and not anyps5.write_port(False) and not anyps5.PORT.exists()
        assert len(ET.parse(ports / "gamelist.xml").getroot()) == 1
        # themes get only what was chosen
        theme = user / "themes/t/logos"
        theme.mkdir(parents=True)
        (theme / "ps4.svg").write_text('<svg fill="#ffffff"/>')
        (theme / "ps4-w.svg").write_text('<svg fill="#ffffff"/>')
        anyps5.add_artwork()
        offers = [offer[:2] for offer in anyps5.artwork_offers()]
        assert offers == [("t", "logos/ps5-w.svg"), ("t", "logos/ps5.svg")], offers
        assert not list(theme.glob("ps5*"))
        anyps5.choose_theme_artwork(offers[1:])
        assert [path.name for path in theme.glob("ps5*")] == ["ps5.svg"]
        anyps5.choose_theme_artwork([])
        assert not list(theme.glob("ps5*"))
        window = runpy.run_path(str(home / "anyps5-converter"), run_name="converter")
        for name in ("ACTIONS", "SETTINGS"):
            assert all(callable(action) for action in window[name].values())
        assert not [name for name in window["ACTIONS"] if "mulator" in name], list(window["ACTIONS"])
    print("All checks passed.")


if __name__ == "__main__":
    main()
