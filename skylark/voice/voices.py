from dataclasses import dataclass

_PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


@dataclass(frozen=True)
class Voice:
    label: str
    folder: str

    def address(self, name: str) -> str:
        return f"{self.folder}/{name}"


VOICES = {
    "pl_PL-justyna_wg_glos-medium": Voice(
        "Justyna", "https://huggingface.co/WitoldG/polish_piper_models/resolve/main"
    ),
    "pl_PL-gosia-medium": Voice("Gosia", f"{_PIPER}/pl/pl_PL/gosia/medium"),
    "pl_PL-darkman-medium": Voice("Darkman", f"{_PIPER}/pl/pl_PL/darkman/medium"),
    "pl_PL-mc_speech-medium": Voice("MC Speech", f"{_PIPER}/pl/pl_PL/mc_speech/medium"),
    "en_US-lessac-medium": Voice("Lessac (US)", f"{_PIPER}/en/en_US/lessac/medium"),
    "en_GB-alba-medium": Voice("Alba (GB)", f"{_PIPER}/en/en_GB/alba/medium"),
    "de_DE-thorsten-medium": Voice("Thorsten", f"{_PIPER}/de/de_DE/thorsten/medium"),
    "uk_UA-ukrainian_tts-medium": Voice("Ukrainian TTS", f"{_PIPER}/uk/uk_UA/ukrainian_tts/medium"),
    "cs_CZ-jirka-medium": Voice("Jirka", f"{_PIPER}/cs/cs_CZ/jirka/medium"),
    "es_ES-davefx-medium": Voice("Davefx", f"{_PIPER}/es/es_ES/davefx/medium"),
    "fr_FR-siwis-medium": Voice("Siwis", f"{_PIPER}/fr/fr_FR/siwis/medium"),
}
FALLBACK = "en_US-lessac-medium"


def language_of(name: str) -> str:
    return name.split("_")[0].lower()


def default_for(language: str) -> str:
    return next((name for name in VOICES if language_of(name) == language), FALLBACK)
