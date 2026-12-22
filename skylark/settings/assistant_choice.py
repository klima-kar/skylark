from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from skylark.assistant import t3
from skylark.assistant.t3 import Model, Provider
from skylark.settings.choices import Option, option
from skylark.settings.preferences import Preferences
from skylark.settings.texts import tr

FAST_YET_CAPABLE = "sonnet"
LEAST_THINKING = "low"


class AssistantChoice(QObject):
    changed = pyqtSignal()

    def __init__(self, settings: Preferences) -> None:
        super().__init__()
        self._settings = settings
        self._providers = t3.providers()
        settings.changed.connect(self.changed)

    @pyqtProperty("QVariantList", notify=changed)
    def providers(self) -> list[Option]:
        chosen = self._settings.config.assistant_provider
        options = [
            option(known["id"], known["label"] + ("" if known["ready"] else tr(" (not signed in)")))
            for known in self._providers
        ]
        if chosen not in [known["id"] for known in options]:
            options.append(option(chosen, tr("{name} (not in T3 Code)", name=chosen)))
        return options

    @pyqtProperty("QVariantList", notify=changed)
    def models(self) -> list[Option]:
        chosen = self._settings.config.assistant_model
        options = [option(model["id"], model["label"]) for model in self._models()]
        if chosen not in [known["id"] for known in options]:
            options.append(option(chosen, tr("{name} (typed in)", name=chosen)))
        return options

    @pyqtProperty("QVariantList", notify=changed)
    def modelOptions(self) -> list[dict[str, Any]]:
        chosen = self._chosen_options()
        return [
            {**known, "value": chosen.get(known["id"], known["default"])} for known in self._model_options()
        ]

    @pyqtProperty(str, notify=changed)
    def limitation(self) -> str:
        provider = self._provider()
        if provider is None:
            return tr(
                "T3 Code does not have this provider. Switch it on and sign in there: Settings → Providers."
            )
        if provider["hooks"]:
            return ""
        return tr(
            "{name} hears “stop” and corrections only when it next uses the desktop, "
            "and its terminal commands do not ask for consent.",
            name=provider["label"],
        )

    @pyqtSlot(str)
    def pickProvider(self, identifier: str) -> None:
        provider = self._find_provider(identifier)
        if provider and self._settings.put("assistant_provider", identifier):
            self.pickModel(_best_for_a_voice(provider)["id"])

    @pyqtSlot(str)
    def pickModel(self, identifier: str) -> None:
        identifier = identifier.strip()
        if not identifier:
            return
        options_before = self._chosen_options()
        self._settings.put("assistant_model", identifier)
        self._settings.put("assistant_options", self._options_kept_or_fastest(options_before))
        self._settings.announce()

    @pyqtSlot(str, str)
    def pickOption(self, identifier: str, value: str) -> None:
        chosen = self._settings.config.assistant_options
        others = [entry for entry in chosen if entry.split("=", 1)[0] != identifier]
        self._settings.set("assistant_options", [*others, f"{identifier}={value}"])

    def _options_kept_or_fastest(self, before: dict[str, str]) -> list[str]:
        entries = []
        for known in self._model_options():
            choices = [choice["id"] for choice in known["choices"]]
            wanted = (before.get(known["id"]), LEAST_THINKING)
            value = next((value for value in wanted if value in choices), None)
            if value:
                entries.append(f"{known['id']}={value}")
        return entries

    def _chosen_options(self) -> dict[str, str]:
        return dict(entry.split("=", 1) for entry in self._settings.config.assistant_options if "=" in entry)

    def _find_provider(self, identifier: str) -> Provider | None:
        return next((known for known in self._providers if known["id"] == identifier), None)

    def _provider(self) -> Provider | None:
        return self._find_provider(self._settings.config.assistant_provider)

    def _models(self) -> list[Model]:
        provider = self._provider()
        return provider["models"] if provider else []

    def _model_options(self) -> list[t3.Option]:
        chosen = self._settings.config.assistant_model
        return next((model["options"] for model in self._models() if model["id"] == chosen), [])


def _best_for_a_voice(provider: Provider) -> Model:
    models = provider["models"]
    fast = [model for model in models if provider["hooks"] and FAST_YET_CAPABLE in model["id"]]
    default = [model for model in models if model["default"]]
    return [*fast, *default, *models][0]
