#!/usr/bin/env python3
# Brings changes from PS5 on Batocera into this add-on.
# SPDX-License-Identifier: GPL-2.0-or-later
"""tools/sync.py <clone of rmach89/ps5bato>

Everything that changed in its addon/ folder since the commit in tools/synced-from is merged into ours. What is only
about its emulators is left out. A change that meets one of ours and is not about the emulators stops the sync, so a
person can look at it; nothing is published then. install.sh, README.md and the menu entries are this add-on's own."""
import difflib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
RECORD = HERE / "tools/synced-from"
EMULATORS = re.compile(rb"kyty|sharp_?emu|SHARP_OPTIONS|optional|addcont|emulator|brotli", re.I)
CONFLICT = re.compile(rb"^<{7} [^\n]*\n(.*?)^\|{7} [^\n]*\n(.*?)^={7}\n(.*?)^>{7} [^\n]*\n", re.S | re.M)


def git(repo, *arguments):
    return subprocess.run(["git", "-C", str(repo), *arguments], check=True, stdout=subprocess.PIPE).stdout


def about_emulators(before, after):
    """Whether every change between the two mentions the emulators."""
    before, after = before.splitlines(), after.splitlines()
    return all(EMULATORS.search(b"\n".join(before[a:b] + after[c:d]))
               for kind, a, b, c, d in difflib.SequenceMatcher(None, before, after, False).get_opcodes()
               if kind != "equal")


def merge(ours, base, theirs):
    """(merged text, hunks left out); raises ValueError for a clash that is not about the emulators."""
    with tempfile.TemporaryDirectory() as folder:
        files = [Path(folder, name) for name in ("ours", "base", "theirs")]
        for file, data in zip(files, (ours, base, theirs)):
            file.write_bytes(data)
        done = subprocess.run(["git", "merge-file", "-p", "--diff3", *map(str, files)], stdout=subprocess.PIPE)
    if done.returncode < 0 or done.returncode > 127:
        raise ValueError("cannot be merged")
    left_out = 0

    def settle(match):
        nonlocal left_out
        mine, before, after = match.groups()
        if not about_emulators(before, after):
            raise ValueError("the same lines changed in both:\n" + after.decode(errors="replace")[:600])
        left_out += 1
        return mine
    return CONFLICT.sub(settle, done.stdout), left_out


def main(repo):
    base, new = RECORD.read_text().strip(), git(repo, "rev-parse", "HEAD").decode().strip()
    if base == new:
        print("Nothing new.")
        return 0
    problems, lines = [], []
    changes = git(repo, "diff", "--no-renames", "--name-status", "-z", base, new, "--", "addon").decode().split("\0")
    for kind, name in zip(changes[::2], changes[1::2]):
        own = HERE / name
        before = git(repo, "show", f"{base}:{name}") if kind != "A" else b""
        after = git(repo, "show", f"{new}:{name}") if kind != "D" else b""
        if kind == "A":
            if own.exists():
                problems.append(f"{name}: new in both")
            elif EMULATORS.search(name.encode()) or b"\0" not in after and EMULATORS.search(after):
                lines.append(f"{name}: left out, it is about the emulators")
            else:
                own.parent.mkdir(parents=True, exist_ok=True)
                own.write_bytes(after)
                lines.append(f"{name}: added")
        elif not own.exists():
            continue
        elif kind == "D":
            if own.read_bytes() == before:
                own.unlink()
                lines.append(f"{name}: removed")
            else:
                problems.append(f"{name}: removed there, and different here")
        elif own.read_bytes() == before:
            own.write_bytes(after)
            lines.append(f"{name}: updated")
        else:
            try:
                merged, left_out = merge(own.read_bytes(), before, after)
            except ValueError as error:
                problems.append(f"{name}: {error}")
                continue
            if merged != own.read_bytes():
                own.write_bytes(merged)
                lines.append(f"{name}: merged" + (f", {left_out} emulator changes left out" if left_out else ""))
    if git(repo, "diff", "--name-only", base, new, "--", "install.sh"):
        lines.append("install.sh changed there; this add-on has its own")
    if problems:
        print("Not synced with PS5 on Batocera. To do by hand:\n\n" + "\n".join(f"- {text}" for text in problems))
        return 1
    RECORD.write_text(new + "\n")
    print(f"PS5 on Batocera changes up to {new[:7]}\n\n" + ("\n".join(f"- {line}" for line in lines)
                                                             or "Nothing for this add-on."))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
