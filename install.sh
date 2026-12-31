#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Installs, updates or removes AnyPS5 on Batocera: the AnyPS5 converter and a PS5 artwork scraper.
#
#   curl -L https://github.com/rmach89/anyps5bato/raw/refs/heads/main/install.sh | bash
#   curl -L https://github.com/rmach89/anyps5bato/raw/refs/heads/main/install.sh | bash -s -- --uninstall
#
# SBUA's and BUA's menus run it with --from-sbua or --from-bua: they update the add-on then, and the converter does not.
# The converter's "Update everything" runs it with --from-app: AnyPS5 is updated to the newest version too.
#
# Installs to /userdata/system/add-ons/anyps5bato, adds a PlayStation 5 system to EmulationStation, and adds
# the AnyPS5 converter to F1 > Applications.
# Games go in /userdata/roms/ps5. Running it again updates the add-on and keeps games, saves and settings.
# Removing it keeps the games, the saves in /userdata/saves/ps5 and the PS5 options in batocera.conf.

set -euo pipefail

ADDON=/userdata/system/add-ons/anyps5bato
# PS5 on Batocera, which has AnyPS5 and the scraper too
BIGGER=/userdata/system/add-ons/ps5
# SBUA's and BUA's KytyPS5 add-on
KYTY=/userdata/system/add-ons/kytyps5
SERVICE=/userdata/system/services/anyps5bato
ES_CONFIG=/userdata/system/configs/emulationstation
BATOCERA_CONF=/userdata/system/batocera.conf
REPOSITORY=rmach89/anyps5bato
SOURCE=https://github.com/$REPOSITORY/archive/refs/heads/main.tar.gz

# EmulationStation reloads its systems and game lists without restarting, so the F1 menu keeps working.
# Only when it does not answer is it restarted.
reload_es() {
    if curl -fs --noproxy '*' --max-time 5 http://127.0.0.1:1234/reloadgames >/dev/null 2>&1; then
        echo "EmulationStation is reloading the game lists."
    elif pidof emulationstation >/dev/null 2>&1; then
        echo "Restarting EmulationStation..."
        killall -9 emulationstation || true
    fi
}

fail() {
    echo "$1" >&2
    exit 1
}

es_files() {
    (cat "$ES_CONFIG"/es_*_anyps5.cfg "/userdata/roms/ports/AnyPs5 Converter and scraper.sh" 2>/dev/null || true) | md5sum
}

copy_files() {
    local from="$1" file name
    for file in "$from"/addon/*; do
        name=$(basename "$file")
        case "$name" in
            service) continue ;;
            launcher | mix | buttons)
                # mix: the combined picture templates; ones the user added stay
                mkdir -p "$ADDON/$name"
                cp -r "$file/." "$ADDON/$name/"
                continue
                ;;
            anyps5.conf) [ -e "$ADDON/anyps5.conf" ] && continue ;;
        esac
        # nothing else comes as a folder; a stray one such as __pycache__ is left out
        [ -d "$file" ] && continue
        cp "$file" "$ADDON/$name"
    done
    chmod 755 "$ADDON/anyps5.py" "$ADDON/anyps5-converter"
}

install() {
    local from_app="$1" store="$2" here="" commit="" es_before

    if [ "$(uname -m)" != x86_64 ]; then
        fail "This add-on only has x86_64 builds. This machine is $(uname -m)."
    fi
    if ! command -v batocera-services >/dev/null || [ ! -d /userdata/system ]; then
        fail "This installer only runs on Batocera (version 38 or newer, with services)."
    fi
    if [ -f "$BIGGER/anyps5.py" ]; then
        fail "PS5 on Batocera is installed, and it already has the AnyPS5 converter and the scraper.
Nothing was changed. To use this add-on instead, uninstall PS5 on Batocera first. Games and saves are kept,
but artwork site logins have to be entered again."
    fi

    # The add-on's files are beside this script, or downloaded when it was piped into bash
    if [ -n "${BASH_SOURCE[0]:-}" ]; then
        here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
    fi
    if [ -z "$here" ] || [ ! -f "$here/addon/anyps5.py" ]; then
        echo "Downloading AnyPS5 on Batocera..."
        here=$(mktemp -d /tmp/anyps5bato-install.XXXXXX)
        # shellcheck disable=SC2064
        trap "rm -rf '$here'" EXIT
        # the newest commit, so the converter can tell later when there is a newer one
        commit=$(curl -fsSL --max-time 20 -H "Accept: application/vnd.github.sha" \
            "https://api.github.com/repos/$REPOSITORY/commits/main" 2>/dev/null || true)
        if [[ "$commit" =~ ^[0-9a-f]{40}$ ]]; then
            SOURCE="https://github.com/$REPOSITORY/archive/$commit.tar.gz"
        else
            commit=""
        fi
        curl -fsSL "$SOURCE" | tar xz -C "$here" --strip-components=1 || fail "Failed to download the add-on."
    elif command -v git >/dev/null && git -C "$here" rev-parse HEAD >/dev/null 2>&1; then
        commit=$(git -C "$here" rev-parse HEAD)
    fi

    es_before=$(es_files)
    mkdir -p "$ADDON" "$(dirname "$SERVICE")" "$ES_CONFIG" /userdata/saves/ps5
    # The ROM folder may be a link to another drive, which can be unplugged
    [ -L /userdata/roms/ps5 ] || mkdir -p /userdata/roms/ps5
    copy_files "$here"
    if [ -n "$commit" ]; then
        echo "$commit" >"$ADDON/.commit"
    fi

    # whose menu it was installed from, if any: that one updates it
    if [ -n "$store" ]; then
        echo "$store" >"$ADDON/.managed-by"
    elif [ -z "$from_app" ]; then
        rm -f "$ADDON/.managed-by"
    fi

    echo "Checking this computer:"
    python3 "$ADDON/anyps5.py" check || echo "Continuing, but games will not run until the problems above are solved."
    echo

    if [ -n "$from_app$store" ]; then
        # an update from a store's menu runs this again, so it gets the newest version
        python3 "$ADDON/anyps5.py" setup --update --local "$here"
    fi
    if [ -z "$from_app" ]; then
        # the version the add-on names, when there is none yet
        python3 "$ADDON/anyps5.py" setup --local "$here"
    fi

    cp "$here/addon/service" "$SERVICE"
    chmod 755 "$SERVICE"
    batocera-services enable anyps5bato
    batocera-services restart anyps5bato
    # show game folders that are already there as one game each
    python3 "$ADDON/anyps5.py" tidy || true

    echo
    if [ -n "$from_app" ]; then
        echo "AnyPS5 on Batocera is up to date."
        if [ "$es_before" != "$(es_files)" ]; then
            reload_es
        fi
        return
    fi
    echo "AnyPS5 on Batocera is installed. Put your PS5 games in /userdata/roms/ps5."
    echo "F1 > Applications > batocera.linux has the AnyPS5 converter (PS5 Scraper on Batocera 42 and older)."
    echo "It is under Ports in EmulationStation too; its settings can turn that off."
    echo "If a game exits right away, check its log in /userdata/system/logs."
    reload_es
}

# Only the uninstaller calls this: an update keeps the folder with its settings
remove_folder() {
    local dir="$1"
    rm -rf "${dir:?}"
}

uninstall() {
    # remove as much as possible, even if one step fails
    set +e
    echo "Removing AnyPS5 on Batocera..."
    if [ -f "$ADDON/anyps5.py" ]; then
        python3 "$ADDON/anyps5.py" stop >/dev/null 2>&1
        python3 "$ADDON/anyps5.py" unlink
        python3 "$ADDON/anyps5.py" menu --remove
        python3 "$ADDON/anyps5.py" artwork --remove
        # PS5 on Batocera uses the same game list entries
        [ -f "$BIGGER/anyps5.py" ] || python3 "$ADDON/anyps5.py" tidy --remove
    fi
    # only programs started from its folder, not a terminal or editor that mentions it
    pkill -f "^([^ ]*python3 )?$ADDON/" >/dev/null 2>&1

    # every file here is our own; the KytyPS5 add-on's stay as they are
    rm -f "$ES_CONFIG"/es_{systems_anyps5,systems_ps5_anyps5,features_anyps5}.cfg \
        /userdata/system/.local/lib/python3*/site-packages/anyps5bato.pth
    if [ -f "$BATOCERA_CONF" ] && [ ! -f "$BIGGER/anyps5.py" ]; then
        sed -i '/^ps5\[".*"\]\.\(emulator\|core\)=anyps5$/d' "$BATOCERA_CONF"
        if [ -d "$KYTY" ]; then
            sed -i 's/^\(ps5\.emulator\|ps5\.core\)=anyps5$/\1=kyty/' "$BATOCERA_CONF"
        else
            sed -i '/^ps5\.emulator=anyps5$/d; /^ps5\.core=anyps5$/d' "$BATOCERA_CONF"
        fi
    fi

    if [ -f "$SERVICE" ]; then
        batocera-services disable anyps5bato
        rm -f "$SERVICE"
    fi
    remove_folder "$ADDON"
    rm -f /userdata/system/logs/anyps5.log /userdata/system/logs/anyps5-convert.log \
        /userdata/system/logs/anyps5-update.log /userdata/system/logs/pkg-extract.log

    echo "AnyPS5 on Batocera has been removed. Games in /userdata/roms/ps5 and saves in /userdata/saves/ps5 were kept."
    reload_es
}

main() {
    case "${1:-}" in
        "") install "" "" ;;
        --from-app) install from-app "" ;;
        --from-sbua) install "" SBUA ;;
        --from-bua) install "" BUA ;;
        --uninstall) uninstall ;;
        *) fail "Usage: install.sh [--from-sbua | --from-bua | --from-app | --uninstall]" ;;
    esac
}

# Everything is in functions, so a download that breaks off halfway runs nothing
main "$@" </dev/null
