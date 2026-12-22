from collections.abc import Callable
from pathlib import Path

from skylark import config
from skylark.config import Config
from skylark.daemon.background import in_thread
from skylark.i18n import into, tr_in
from skylark.voice.speaker import Speaker

PIPER_SETTINGS = frozenset({"voice_path", "tts_python"})
VOICE_SETTINGS = PIPER_SETTINGS | {"tts_enabled"}


class Voice:
    def __init__(
        self,
        settings: Config,
        make_speaker: Callable[[Path, Path], Speaker],
        on_change: Callable[[], None],
    ) -> None:
        self._settings = settings
        self._on_change = on_change
        self._speaker = make_speaker(self._python, settings.voice_path)
        self._warm()

    @property
    def speaking(self) -> bool:
        return self._speaker.speaking

    @property
    def last_text(self) -> str:
        return self._speaker.last_text

    def say(self, text: str, wait: bool = False, after_current: bool = False) -> None:
        if not self._settings.tts_enabled:
            return
        text = into(text, self._settings.voice_language)
        if wait:
            self._read_aloud(text, after_current)
        else:
            in_thread(self._read_aloud, text, after_current, name="say")

    def repeat(self) -> None:
        self.say(self.last_text)

    def play_sample(self) -> None:
        if not self.speaking:
            text = tr_in(self._settings.voice_language, "This is how I will speak now.")
            in_thread(self._read_aloud, text, name="sample")

    def set_speed(self, speed: float) -> None:
        config.write("tts_speed", speed)
        self._settings.tts_speed = speed

    def set_volume(self, volume: float) -> None:
        config.write("tts_volume", volume)
        self._settings.tts_volume = volume
        self.play_sample()

    def adapt(self, changed: set[str]) -> None:
        if changed & PIPER_SETTINGS:
            self._speaker.use(self._python, self._settings.voice_path)
        if "tts_enabled" in changed and not self._settings.tts_enabled:
            self.stop()
        self._warm()

    def stop(self) -> None:
        self._speaker.stop()

    def close(self) -> None:
        self._speaker.close()

    @property
    def _python(self) -> Path:
        return Path(self._settings.tts_python).expanduser()

    def _warm(self) -> None:
        if self._settings.tts_enabled:
            in_thread(self._speaker.warm, name="tts-warm")

    def _read_aloud(self, text: str, after_current: bool = False) -> None:
        speed, volume = self._settings.tts_speed, self._settings.tts_volume
        self._speaker.say(text, speed, self._on_change, volume, after_current)
