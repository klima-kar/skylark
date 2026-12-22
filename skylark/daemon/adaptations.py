from skylark.background import in_thread
from skylark.config import Config
from skylark.daemon.chimes import Chimes
from skylark.daemon.settings_changes import Reaction
from skylark.daemon.voice import VOICE_SETTINGS, Voice
from skylark.desktop.accessibility import Controls
from skylark.desktop.desk import Desk
from skylark.i18n import tr
from skylark.input.shortcuts import Shortcuts
from skylark.speech.backend import Backend

SHORTCUT_SETTINGS = frozenset(
    {"ui", "shortcut_dictate", "shortcut_new", "shortcut_continue", "shortcut_hold"}
)
MODEL_SETTINGS = frozenset(
    {
        "gpu_model",
        "gpu_fallback_model",
        "cpu_model",
        "spoken",
        "style",
        "hotwords",
        "vocabulary",
        "beam_size",
        "command_style",
        "command_words",
        "models_dir",
        "cpu_python",
        "cpu_threads",
        "gpu_runtime",
        "image",
    }
)


def adaptations(
    settings: Config,
    chimes: Chimes,
    desk: Desk,
    voice: Voice,
    controls: Controls,
    shortcuts: Shortcuts,
    backend: Backend,
) -> list[Reaction]:
    return [
        Reaction(frozenset({"sound_volume"}), lambda _changed: chimes.tune()),
        Reaction(frozenset({"desk_screens"}), lambda _changed: desk.read_screens()),
        Reaction(VOICE_SETTINGS, voice.adapt),
        Reaction(frozenset({"accessibility"}), lambda _changed: warm_controls(settings, controls)),
        Reaction(SHORTCUT_SETTINGS, lambda _changed: apply_shortcuts(settings, shortcuts)),
        Reaction(frozenset({"mode"}), lambda _changed: _leave_the_other_device(settings, backend)),
        Reaction(MODEL_SETTINGS, lambda _changed: _load_the_model_again(backend)),
    ]


def apply_shortcuts(settings: Config, shortcuts: Shortcuts) -> None:
    shortcuts.apply(
        {
            "dictate": settings.shortcut_dictate,
            "new": settings.shortcut_new,
            "continue": settings.shortcut_continue,
        }
    )


def warm_controls(settings: Config, controls: Controls) -> None:
    if settings.accessibility:
        in_thread(controls.warm, name="a11y-warm")


def _leave_the_other_device(settings: Config, backend: Backend) -> None:
    match settings.mode:
        case "cpu":
            backend.unload("gpu", tr("mode: CPU only"))
        case "gpu":
            backend.unload("cpu", tr("mode: GPU only"))


def _load_the_model_again(backend: Backend) -> None:
    backend.unload_all(tr("the model's settings changed: it will be loaded again"))
    backend.keep_ready()
