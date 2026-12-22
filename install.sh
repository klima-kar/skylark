#!/usr/bin/env bash
# Install Skylark (the `dyktafon` command and service) from this repo: Fedora, KDE Plasma 6, Wayland.
# Never asks anything and is safe to run again: it links, creates what is missing and leaves the rest
# alone. INSTALL.md is the walkthrough (written for an agent).
#
#   ./install.sh --system     what needs root: packages and access to /dev/uinput (sudo or pkexec asks)
#   ./install.sh              the rest, for this user: links, Whisper, voice, models, service, assistant
#   ./install.sh --gpu        the same, and Whisper on the graphics card (AMD: an image of ~20 GB; NVIDIA: CUDA wheels)
#   ./install.sh --links      only the links and your own files (first step, or after moving the repo)
#   ./install.sh --uninstall  stop the service and remove what this script linked and registered
#
# A Logitech mouse button through Solaar, when DYKTAFON_MOUSE names the mouse as `solaar show` does:
#   DYKTAFON_MOUSE="MX Vertical" DYKTAFON_MOUSE_KEY="DPI Switch" DYKTAFON_MOUSE_DPI=800 ./install.sh
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
SHARE=${XDG_DATA_HOME:-$HOME/.local/share}
DATA=$SHARE/dyktafon
CONF=${XDG_CONFIG_HOME:-$HOME/.config}
BIN=$HOME/.local/bin/dyktafon
IMAGE_DEFAULT=localhost/dyktafon-whisper

say() { printf '\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!! %s\033[0m\n' "$*"; }
die() { printf '\033[31m!! %s\033[0m\n' "$*" >&2; exit 1; }

# Every message is given twice, in English and in Polish: `t "English" "Polish"`.
t() { if [ "$UI" = pl ]; then printf %s "$2"; else printf %s "$1"; fi; }

# Python with this repo's modules: `py 'code' args…`
py() {
    local code=$1
    shift
    /usr/bin/python3 -I -c 'import sys
sys.path.insert(0, sys.argv.pop(1))
exec(sys.argv.pop(1))' "$REPO" "$code" "$@"
}

# The language: the one chosen in the settings, else the system's (before Python is there: LANG).
UI=$(py 'from dyktafon import config, i18n
print(config.load()[0].ui if config.CONFIG_FILE.exists() else i18n.system())' 2>/dev/null) || case ${LC_ALL:-${LANG:-}} in pl*) UI=pl ;; *) UI=en ;; esac

# A setting as the daemon sees it (config.toml over the defaults), with ~ expanded.
setting() {
    py 'import os
from dyktafon import config
print(os.path.expanduser(str(getattr(config.load()[0], sys.argv[1]))))' "$1"
}

# Every link into the repo: "file in the repo|where the system looks for it".
LINKS=(
    "install/dyktafon|$BIN"
    "install/dyktafon.service|$CONF/systemd/user/dyktafon.service"
    "install/dyktafon.desktop|$SHARE/applications/dyktafon.desktop"
    "assets/logo.svg|$SHARE/icons/hicolor/scalable/apps/dyktafon.svg"
    "config.toml|$CONF/dyktafon/config.toml"
)

# ln -sfn, but an existing real file is kept as *.bak first.
link() {
    local src=$1 dst=$2
    mkdir -p "$(dirname "$dst")"
    if [ -e "$dst" ] && [ ! -L "$dst" ]; then
        mv --backup=numbered "$dst" "$dst.bak"
        warn "$(t "$dst was there: kept as $dst.bak" "$dst istniał: zostawiony jako $dst.bak")"
    fi
    ln -sfn "$src" "$dst"
    echo "   $dst -> $src"
}

links() {
    say "$(t "Links" "Dowiązania")"
    local pair
    for pair in "${LINKS[@]}"; do
        link "$REPO/${pair%%|*}" "${pair#*|}"
    done
    # An older install linked the Solaar rules too: renew that link after the repo moves.
    if [ -L "$CONF/solaar/rules.yaml" ] && [[ $(readlink "$CONF/solaar/rules.yaml") == */install/solaar-rules.yaml ]]; then
        link "$REPO/install/solaar-rules.yaml" "$CONF/solaar/rules.yaml"
    fi
    # WHY: T3 can't change a project's root. A project made at another path (assistant_project in
    # config.toml) is a link to asystent/, renewed here after the repo moves.
    local project
    project=$(setting assistant_project)
    if [ -L "$project" ]; then
        link "$REPO/asystent" "$project"
    fi
    case ":$PATH:" in
        *":$HOME/.local/bin:"*) ;;
        *) warn "$(t "~/.local/bin is not in this shell's PATH: use $BIN" "~/.local/bin nie jest w PATH tej powłoki: używaj $BIN")" ;;
    esac
}

# Your own files: made from the examples once, never overwritten, ignored by git.
personal() {
    say "$(t "Your files" "Twoje pliki")"
    local pair src dst
    for pair in "config.example.toml|config.toml" "asystent/CLAUDE.local.example.md|asystent/CLAUDE.local.md"; do
        src=$REPO/${pair%%|*} dst=$REPO/${pair#*|}
        if [ -e "$dst" ]; then
            echo "   $dst"
        else
            # An older install may keep its settings as a real file in ~/.config.
            if [ "${pair#*|}" = config.toml ] && [ -f "$CONF/dyktafon/config.toml" ]; then
                src=$CONF/dyktafon/config.toml
            fi
            cp -L "$src" "$dst"
            warn "$(t "$dst: a new file, fill it in" "$dst: nowy plik, uzupełnij go")"
        fi
    done
}

as_root() {
    if [ "$(id -u)" = 0 ]; then "$@"
    elif sudo -n true 2>/dev/null || [ -t 0 ]; then sudo "$@"
    else pkexec "$@"  # no terminal to type a password in (an agent): KDE asks in a window
    fi
}

system() {
    say "$(t "System packages" "Pakiety systemowe")"
    command -v dnf >/dev/null || die "$(t "this is not Fedora: install the counterparts of the packages in dyktafon/doctor.py (RPMS, COMMANDS)" "to nie Fedora: zainstaluj odpowiedniki pakietów z dyktafon/doctor.py (RPMS, COMMANDS)")"
    [ -x /usr/bin/python3 ] || as_root dnf install -y python3
    local found missing
    found=$(py 'from dyktafon.doctor import missing_packages
print(*missing_packages())')
    read -ra missing <<<"$found"
    if [ -e /dev/kfd ] && ! command -v podman >/dev/null; then
        missing+=(podman)  # Whisper on an AMD card runs in a container
    fi
    if [ ${#missing[@]} -gt 0 ]; then
        as_root dnf install -y "${missing[@]}"
    else
        echo "   $(t "complete" "komplet")"
    fi
    say "$(t "Access to /dev/uinput (typing and clicking)" "Dostęp do /dev/uinput (wpisywanie i klikanie)")"
    if [ -w /dev/uinput ]; then
        echo "   $(t "there" "jest")"
    else
        as_root sh -ec 'install -m644 "$1" /etc/udev/rules.d/60-dyktafon.rules
echo uinput > /etc/modules-load.d/dyktafon.conf
modprobe uinput
udevadm control --reload
udevadm trigger --action=change /dev/uinput
udevadm settle' sh "$REPO/install/60-dyktafon.rules"
        [ -w /dev/uinput ] && echo "   $(t "given" "nadany")" || warn "$(t "it starts working after the next login" "zacznie działać po ponownym zalogowaniu")"
    fi
}

uninstall() {
    say "$(t "Service" "Usługa")"
    systemctl --user disable --now dyktafon.service 2>/dev/null || true
    if command -v claude >/dev/null; then
        (cd "$REPO" && claude mcp remove -s local dyktafon >/dev/null 2>&1) && echo "   $(t "MCP server unregistered from Claude Code" "serwer MCP wyrejestrowany z Claude Code")" || true
    fi
    say "$(t "Links" "Dowiązania")"
    local pair dst
    for pair in "${LINKS[@]}" "install/solaar-rules.yaml|$CONF/solaar/rules.yaml"; do
        dst=${pair#*|}
        if [ -L "$dst" ] && [ "$(readlink -f "$dst")" = "$(readlink -f "$REPO/${pair%%|*}")" ]; then
            rm "$dst"
            echo "   $(t "removed: $dst" "usunięte: $dst")"
        fi
    done
    systemctl --user daemon-reload
    local state=${XDG_STATE_HOME:-$HOME/.local/state}/dyktafon
    if [ "$UI" = pl ]; then
        cat <<EOF

Zostało (usuń sam, jeśli niepotrzebne):
   $DATA  środowiska i głosy
   ~/.cache/dyktafon  modele Whispera
   $state  historia i nagrania
   $REPO/config.toml, $REPO/asystent/*.local.md  Twoje ustawienia i notatki
   obraz podmana $IMAGE_DEFAULT (podman rmi)
   projekt asystenta w T3 Code (t3 project remove)
   reguły Dyktafonu w $CONF/solaar/rules.yaml, /etc/udev/rules.d/60-dyktafon.rules, /etc/modules-load.d/dyktafon.conf
EOF
    else
        cat <<EOF

Left behind (remove it yourself if you don't need it):
   $DATA  environments and voices
   ~/.cache/dyktafon  Whisper's models
   $state  history and recordings
   $REPO/config.toml, $REPO/asystent/*.local.md  your settings and notes
   the podman image $IMAGE_DEFAULT (podman rmi)
   the assistant's project in T3 Code (t3 project remove)
   dyktafon's rules in $CONF/solaar/rules.yaml, /etc/udev/rules.d/60-dyktafon.rules, /etc/modules-load.d/dyktafon.conf
EOF
    fi
}

venv() {  # venv FOLDER REQUIREMENTS…
    local dir=$1
    shift
    [ -x "$dir/bin/python" ] || uv venv -q --python 3.12 "$dir"
    VIRTUAL_ENV=$dir uv pip install -q "$@"
    echo "   $dir"
}

speech() {
    say "$(t "Whisper on the processor" "Whisper na procesorze")"
    venv "$DATA/venv" -r "$REPO/install/requirements-whisper-cpu.txt"
    if [ "$(setting tts_enabled)" = True ]; then
        say "$(t "The assistant's voice (Piper)" "Głos asystenta (Piper)")"
        venv "$DATA/tts/piper-venv" -r "$REPO/install/requirements-piper.txt"
        local voice
        voice=$(setting voice)
        case $voice in
            /*) [ -s "$voice" ] && echo "   $voice" || warn "$(t "there is no voice file $voice" "brak pliku głosu $voice")" ;;
            *) "$BIN" fetch voice "$voice" | sed 's/^/   /' || warn "$(t "the voice was not downloaded: dyktafon fetch voice $voice" "głos się nie pobrał: dyktafon fetch voice $voice")" ;;
        esac
    fi
}

graphics() {
    say "$(t "Whisper on the graphics card" "Whisper na karcie graficznej")"
    local how image
    how=$(py 'from dyktafon import config, gpu
print(gpu.runtime(config.load()[0].gpu_runtime) or "")')
    image=$(setting image)
    case $how in
        podman)
            command -v podman >/dev/null || die "$(t "podman is missing: ./install.sh --system" "brak podmana: ./install.sh --system")"
            if podman image exists "$image"; then
                echo "   $(t "the image $image is there" "obraz $image jest")"
            elif [ "$image" != "$IMAGE_DEFAULT" ]; then
                warn "$(t "the image $image set in config.toml is missing: build it, or: dyktafon set image $IMAGE_DEFAULT" "brak obrazu $image ustawionego w config.toml: zbuduj go albo: dyktafon set image $IMAGE_DEFAULT")"
            else
                echo "   $(t "building $image (downloads ROCm, 10 to 20 minutes)" "buduję $image (pobiera ROCm, kilkanaście minut)")"
                podman build -t "$image" "$REPO/docker/whisper"
            fi ;;
        venv)
            venv "$DATA/venv" -r "$REPO/install/requirements-whisper-nvidia.txt" ;;
        *) warn "$(t "no AMD card with ROCm (/dev/kfd) and no NVIDIA card (nvidia-smi): the processor does it" "nie widzę karty AMD z ROCm (/dev/kfd) ani NVIDIA (nvidia-smi): zostaje procesor")" ;;
    esac
}

models() {
    say "$(t "Whisper's models" "Modele Whispera")"
    local names name
    # The models of the devices that are ready here: no 3 GB for a card that is not set up.
    names=$(py 'from pathlib import Path
from dyktafon import config, gpu
c = config.load()[0]
how = gpu.runtime(c.gpu_runtime)
ready = c.mode != "cpu" and (gpu.image_exists(c.image) if how == "podman" else how == "venv" and gpu.cuda_env(Path(c.cpu_python).expanduser()))
print(*dict.fromkeys([c.cpu_model, *([c.gpu_model, c.gpu_fallback_model] if ready else [])]))')
    for name in $names; do
        echo "   $name…"
        "$BIN" fetch whisper "$name" | sed 's/^/   /' || warn "$(t "not downloaded: dyktafon fetch whisper $name" "nie pobrał się: dyktafon fetch whisper $name")"
    done
}

mouse() {
    [ -n "${DYKTAFON_MOUSE:-}" ] || return 0
    say "$(t "Mouse (Solaar)" "Mysz (Solaar)")"
    local mouse=$DYKTAFON_MOUSE key=${DYKTAFON_MOUSE_KEY:-DPI Switch} rules=$CONF/solaar/rules.yaml
    command -v solaar >/dev/null || die "$(t "Solaar is missing: sudo dnf install solaar" "brak Solaara: sudo dnf install solaar")"
    if [ -e "$rules" ] && grep -q dyktafon "$rules"; then
        echo "   $(t "the rules are in $rules" "reguły są w $rules")"
    else
        # Added to your own rules, not in their place.
        mkdir -p "$(dirname "$rules")"
        if [ -e "$rules" ]; then
            cp --backup=numbered "$rules" "$rules.bak"
            sed "1d; s/DPI Switch/$key/" "$REPO/install/solaar-rules.yaml" >>"$rules"
        else
            sed "s/DPI Switch/$key/" "$REPO/install/solaar-rules.yaml" >"$rules"
        fi
        echo "   $(t "added to $rules" "dopisane do $rules")"
    fi
    if ! solaar show "$mouse" >/dev/null 2>&1; then
        warn "$(t "Solaar does not see $mouse (names: solaar show)" "$mouse niewidoczna dla Solaara (nazwy: solaar show)")"
        return 0
    fi
    if [ -n "${DYKTAFON_MOUSE_DPI:-}" ]; then
        solaar config "$mouse" dpi "$DYKTAFON_MOUSE_DPI" >/dev/null && echo "   DPI $DYKTAFON_MOUSE_DPI"
    fi
    # WHY both: Solaar takes the value's name in the desktop's language.
    if solaar config "$mouse" divert-keys "$key" Diverted >/dev/null 2>&1 \
        || solaar config "$mouse" divert-keys "$key" Przekierowany >/dev/null 2>&1; then
        echo "   $(t "“$key” goes to the rules" "„$key” przekierowany do reguł")"
    else
        warn "$(t "could not divert “$key”: set it in Solaar's window (Key/Button Diversion)" "nie udało się przekierować „$key”: ustaw to w oknie Solaara (Key/Button Diversion)")"
    fi
    systemctl --user try-restart app-solaar@autostart.service 2>/dev/null || true
}

assistant() {
    [ "$(setting assistant_enabled)" = True ] || return 0
    say "$(t "The assistant in T3 Code" "Asystent w T3 Code")"
    local t3 project TITLE
    TITLE=$(t "Voice assistant" "Asystent głosowy")
    t3=$(py 'from dyktafon import config, t3
print(t3.cli(config.load()[0]) or "")')
    project=$(setting assistant_project)
    if [ -z "$t3" ]; then
        warn "$(t "there is no T3 Code (https://t3.codes): dictation works without it, the assistant does not" "nie ma T3 Code (https://t3.codes): dyktowanie działa bez niego, asystent nie")"
        return 0
    fi
    if timeout 30 "$t3" thread list --json --project "$project" >/dev/null 2>&1; then
        echo "   $(t "project: $project" "projekt: $project")"
    elif timeout 30 "$t3" project add --title "$TITLE" "$project" >/dev/null; then
        echo "   $(t "project added: $project" "projekt dodany: $project")"
    else
        warn "$(t "could not add the project. Start T3 Code, then:" "nie udało się dodać projektu. Uruchom T3 Code, potem:") $t3 project add --title '$TITLE' '$project'"
    fi
    # WHY local scope: T3 doesn't load a project's .mcp.json (it waits for an interactive approval);
    # local scope is keyed by this git repo and needs none. Other providers get the server from T3 (INSTALL.md).
    if command -v claude >/dev/null; then
        (cd "$REPO" && claude mcp get dyktafon 2>/dev/null | grep -qF "$REPO/dyktafon/mcp_server.py") || (
            cd "$REPO"
            claude mcp remove -s local dyktafon >/dev/null 2>&1 || true
            claude mcp add -s local dyktafon -- /usr/bin/python3 -I "$REPO/dyktafon/mcp_server.py" >/dev/null
        )
        echo "   $(t "desktop tools in Claude Code: dyktafon" "narzędzia pulpitu w Claude Code: dyktafon")"
    else
        warn "$(t "there is no claude command: if Claude is to be the provider, install it and run this script again" "brak polecenia claude: jeśli dostawcą ma być Claude, zainstaluj je i uruchom ten skrypt ponownie")"
    fi
}

service() {
    say "$(t "Service" "Usługa")"
    systemctl --user daemon-reload
    systemctl --user enable dyktafon.service >/dev/null 2>&1
    systemctl --user restart dyktafon.service
    for _ in $(seq 50); do
        "$BIN" status >/dev/null 2>&1 && break
        sleep 0.1
    done
}

GPU=
case "${1:-}" in
    --system) system; exit ;;
    --links) personal; links; exit ;;
    --uninstall) uninstall; exit ;;
    --gpu) GPU=1 ;;
    "") ;;
    *) sed -n '2,/^set /{/^#/s/^# \{0,1\}//p}' "$0"; exit 2 ;;
esac

command -v uv >/dev/null || die "$(t "uv is missing, and maybe other packages: run ./install.sh --system first" "brak uv i być może innych pakietów: najpierw ./install.sh --system")"
personal
links
speech
[ -z "$GPU" ] || graphics
models
mouse
assistant
service
say "$(t "Check" "Sprawdzenie")"
"$BIN" doctor || true
