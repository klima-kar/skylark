#!/usr/bin/env bash
# Install dyktafon from this repo (Fedora KDE, Wayland). Safe to run again: it only links,
# creates what is missing and leaves the rest alone.
#
#   ./install.sh            everything
#   ./install.sh --links    only the links into ~/.config, ~/.local (after moving the repo)
#
# The mouse is set up through Solaar when DYKTAFON_MOUSE names it (its button key too, if other):
#   DYKTAFON_MOUSE="MX Vertical" DYKTAFON_MOUSE_KEY="DPI Switch" DYKTAFON_MOUSE_DPI=800 ./install.sh
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
DATA=${XDG_DATA_HOME:-$HOME/.local/share}/dyktafon
CONF=${XDG_CONFIG_HOME:-$HOME/.config}

say() { printf '\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!! %s\033[0m\n' "$*"; }

# ln -sfn, but an existing real file is kept as *.bak first.
link() {
    local src=$1 dst=$2
    mkdir -p "$(dirname "$dst")"
    if [ -e "$dst" ] && [ ! -L "$dst" ]; then
        mv "$dst" "$dst.bak"
        warn "$dst istniał: zostawiony jako $dst.bak"
    fi
    ln -sfn "$src" "$dst"
    echo "   $dst -> $src"
}

links() {
    say "Dowiązania"
    link "$REPO/install/dyktafon" "$HOME/.local/bin/dyktafon"
    link "$REPO/install/dyktafon.service" "$CONF/systemd/user/dyktafon.service"
    link "$REPO/install/dyktafon.desktop" "$HOME/.local/share/applications/dyktafon.desktop"
    # Only for a mouse set up here, or one that already was: these replace your Solaar rules.
    if [ -n "${DYKTAFON_MOUSE:-}" ] || [ -L "$CONF/solaar/rules.yaml" ]; then
        link "$REPO/install/solaar-rules.yaml" "$CONF/solaar/rules.yaml"
    fi
    link "$REPO/config.toml" "$CONF/dyktafon/config.toml"
    # WHY: T3 can't change a project's root. A project made at another path (assistant_project in
    # config.toml) is a link to asystent/, renewed here after the repo moves.
    local project
    project=$(setting assistant_project)
    if [ -L "$project" ]; then
        link "$REPO/asystent" "$project"
    fi
}

# Your own files: made from the examples once, never overwritten, ignored by git.
personal() {
    say "Twoje pliki"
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
            warn "$dst: nowy plik, uzupełnij go"
        fi
    done
}

# A setting as the daemon sees it (config.toml over the defaults), with ~ expanded.
setting() {
    /usr/bin/python3 -I -c 'import os, sys
sys.path.insert(0, sys.argv[1])
from dyktafon import config
print(os.path.expanduser(str(getattr(config.load()[0], sys.argv[2]))))' "$REPO" "$1"
}

if [ "${1:-}" = "--links" ]; then
    personal
    links
    exit 0
fi

say "Pakiety systemowe"
missing=()
for p in python3-pyqt6 python3-evdev python3-pillow python3-gobject at-spi2-core pipewire-utils wl-clipboard libnotify; do
    rpm -q "$p" >/dev/null 2>&1 || missing+=("$p")
done
command -v ffmpeg >/dev/null || missing+=(ffmpeg-free)
command -v yt-dlp >/dev/null || missing+=(yt-dlp)
command -v uv >/dev/null || warn "brak uv: curl -LsSf https://astral.sh/uv/install.sh | sh"
if [ ${#missing[@]} -gt 0 ]; then
    warn "brakuje: ${missing[*]}"
    echo "   pkexec dnf install ${missing[*]}"
else
    echo "   komplet"
fi
[ -w /dev/uinput ] || warn "/dev/uinput nie jest zapisywalny: wpisywanie tekstu nie zadziała (potrzebna reguła udev uaccess)"

personal
links

say "Whisper na CPU (venv)"
if [ ! -x "$DATA/venv/bin/python" ]; then
    uv venv -q --python 3.12 "$DATA/venv"
fi
VIRTUAL_ENV="$DATA/venv" uv pip install -q -r "$REPO/install/requirements-whisper-cpu.txt"
echo "   $DATA/venv"

say "Piper (odpowiedzi głosem)"
if [ ! -x "$DATA/tts/piper-venv/bin/python" ]; then
    uv venv -q --python 3.12 "$DATA/tts/piper-venv"
fi
VIRTUAL_ENV="$DATA/tts/piper-venv" uv pip install -q -r "$REPO/install/requirements-piper.txt"
VOICES="$DATA/tts/piper-voices"
mkdir -p "$VOICES"
# name|url base (without .onnx)
for v in \
    "pl_PL-justyna_wg_glos-medium|https://huggingface.co/WitoldG/polish_piper_models/resolve/main/pl_PL-justyna_wg_glos-medium" \
    "pl_PL-mc_speech-medium|https://huggingface.co/rhasspy/piper-voices/resolve/main/pl/pl_PL/mc_speech/medium/pl_PL-mc_speech-medium" \
    "pl_PL-gosia-medium|https://huggingface.co/rhasspy/piper-voices/resolve/main/pl/pl_PL/gosia/medium/pl_PL-gosia-medium"; do
    name=${v%%|*}; url=${v#*|}
    for ext in onnx onnx.json; do
        [ -s "$VOICES/$name.$ext" ] || curl -fsSL -o "$VOICES/$name.$ext" "$url.$ext"
    done
    echo "   $name"
done

say "Modele Whispera i obraz GPU"
MODELS=$(setting models_dir)
IMAGE=$(setting image)
whisper_models=(mobiuslabsgmbh/faster-whisper-large-v3-turbo)
if command -v podman >/dev/null && podman image exists "$IMAGE" 2>/dev/null; then
    echo "   obraz $IMAGE jest"
    whisper_models+=(Systran/faster-whisper-large-v3)
else
    warn "brak obrazu $IMAGE: Whisper będzie działał na CPU (README: Whisper na GPU)"
fi
for repo in "${whisper_models[@]}"; do
    if compgen -G "$MODELS/models--${repo/\//--}/snapshots/*/model.bin" >/dev/null; then
        echo "   $repo"
    else
        echo "   pobieram $repo (kilka GB)"
        "$DATA/venv/bin/python" -I -c 'import sys
from huggingface_hub import snapshot_download
snapshot_download(sys.argv[1], cache_dir=sys.argv[2])' "$repo" "$MODELS"
    fi
done

say "Mysz (Solaar)"
MOUSE=${DYKTAFON_MOUSE:-}
KEY=${DYKTAFON_MOUSE_KEY:-DPI Switch}
if [ -z "$MOUSE" ]; then
    echo "   pominięta (DYKTAFON_MOUSE nieustawione); bez Solaara: skrót klawiszowy na dyktafon toggle"
elif solaar show "$MOUSE" >/dev/null 2>&1; then
    if [ -n "${DYKTAFON_MOUSE_DPI:-}" ]; then
        solaar config "$MOUSE" dpi "$DYKTAFON_MOUSE_DPI" >/dev/null && echo "   DPI $DYKTAFON_MOUSE_DPI"
    fi
    # WHY both: Solaar takes the value's name in the desktop's language.
    if solaar config "$MOUSE" divert-keys "$KEY" Diverted >/dev/null 2>&1 \
        || solaar config "$MOUSE" divert-keys "$KEY" Przekierowany >/dev/null 2>&1; then
        echo "   „$KEY” przekierowany do reguł"
    else
        warn "nie udało się przekierować „$KEY”: ustaw to w oknie Solaara (Key/Button Diversion)"
    fi
else
    warn "$MOUSE niewidoczna dla Solaara: ustaw później (README)"
fi

say "Projekt asystenta w T3 Code"
T3=$(setting t3_cli)
PROJECT=$(setting assistant_project)
if [ ! -x "$T3" ]; then
    warn "brak $T3: asystent głosowy wymaga T3 Code i jego CLI (t3_cli w config.toml)"
elif [ -s "${XDG_STATE_HOME:-$HOME/.local/state}/dyktafon/assistant.json" ]; then
    echo "   $PROJECT"  # already in use
elif "$T3" project add --title "Asystent głosowy" "$PROJECT" >/dev/null; then
    echo "   dodany: $PROJECT"
else
    warn "nie udało się dodać projektu: $T3 project add \"$PROJECT\""
fi

say "Narzędzia asystenta (MCP: ekran, nakładka, mysz, klawiatura)"
# WHY local scope: T3 doesn't load a project's .mcp.json (it waits for an interactive approval);
# local scope is keyed by this git repo and needs none.
if command -v claude >/dev/null; then
    (cd "$REPO" && claude mcp get dyktafon >/dev/null 2>&1 \
        || claude mcp add -s local dyktafon -- /usr/bin/python3 -I "$REPO/dyktafon/mcp_server.py" >/dev/null)
    echo "   dyktafon -> $REPO/dyktafon/mcp_server.py"
else
    warn "brak claude CLI: dodaj serwer MCP ręcznie (README)"
fi

say "Usługa"
systemctl --user daemon-reload
systemctl --user enable dyktafon.service >/dev/null 2>&1
systemctl --user restart dyktafon.service
sleep 1
"$HOME/.local/bin/dyktafon" status | head -1
echo
echo "Gotowe. Po zmianie reguł Solaara: systemctl --user restart app-solaar@autostart.service"
