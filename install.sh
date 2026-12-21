#!/usr/bin/env bash
# Install dyktafon from this repo (Fedora KDE, Wayland). Safe to run again: it only links,
# creates what is missing and leaves the rest alone.
#
#   ./install.sh            everything
#   ./install.sh --links    only the links into ~/.config, ~/.local (after moving the repo)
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
    link "$REPO/install/solaar-rules.yaml" "$CONF/solaar/rules.yaml"
    link "$REPO/config.toml" "$CONF/dyktafon/config.toml"
    # WHY: T3 knows the "Asystent głosowy" project by this path and can't change a project root.
    if [ -d "$HOME/Code/asystent" ] && [ ! -L "$HOME/Code/asystent" ]; then
        rm -rf "$HOME/Code/asystent"
    fi
    link "$REPO/asystent" "$HOME/Code/asystent"
}

if [ "${1:-}" = "--links" ]; then
    links
    exit 0
fi

say "Pakiety systemowe"
missing=()
for p in python3-pyqt6 python3-evdev solaar pipewire-utils podman wl-clipboard libnotify; do
    rpm -q "$p" >/dev/null 2>&1 || missing+=("$p")
done
command -v ffmpeg >/dev/null || missing+=(ffmpeg-free)
command -v uv >/dev/null || warn "brak uv: curl -LsSf https://astral.sh/uv/install.sh | sh"
if [ ${#missing[@]} -gt 0 ]; then
    warn "brakuje: ${missing[*]}"
    echo "   pkexec dnf install ${missing[*]}"
else
    echo "   komplet"
fi
[ -w /dev/uinput ] || warn "/dev/uinput nie jest zapisywalny: wpisywanie tekstu nie zadziała (potrzebna reguła udev uaccess)"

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
MODELS=$HOME/.cache/gpu-tools/models
[ -d "$MODELS" ] && echo "   modele: $MODELS" || warn "brak $MODELS: modele ściąga i trzyma gpu-tools (models_dir w config.toml)"
if podman image exists localhost/gpu-tools-whisper 2>/dev/null; then
    echo "   obraz localhost/gpu-tools-whisper jest"
else
    warn "brak obrazu localhost/gpu-tools-whisper (budowany w gpu-tools): bez niego tylko CPU"
fi

say "Mysz (Solaar)"
if solaar show "MX Vertical" >/dev/null 2>&1; then
    solaar config "MX Vertical" dpi 800 >/dev/null && echo "   DPI 800"
    solaar config "MX Vertical" divert-keys "DPI Switch" Przekierowany >/dev/null && echo "   przycisk DPI przekierowany do reguł"
else
    warn "MX Vertical niewidoczna dla Solaara: ustaw później (README)"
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
