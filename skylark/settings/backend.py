from skylark.settings.application import Application
from skylark.settings.assistant_choice import AssistantChoice
from skylark.settings.choices import Choices
from skylark.settings.diagnostics import Diagnostics
from skylark.settings.downloads import Downloads
from skylark.settings.jobs import Jobs
from skylark.settings.knowledge import Knowledge
from skylark.settings.monitors import Monitors
from skylark.settings.mouse_button import MouseButton
from skylark.settings.preferences import Preferences
from skylark.settings.recognition import Recognition
from skylark.settings.service import Service
from skylark.settings.shortcut_recorder import ShortcutRecorder
from skylark.settings.theme import system_theme
from skylark.settings.voices import Voices


class Backend:
    def __init__(self, first_page: str) -> None:
        self.theme = system_theme()
        self.jobs = Jobs()
        self.settings = Preferences(self.jobs)
        self.app = Application(first_page, self.jobs, self.settings)
        self.service = Service(self.jobs, self.settings)
        self.downloads = Downloads(self.jobs)
        self.choices = Choices(self.jobs, self.settings)
        self.monitors = Monitors(self.jobs, self.settings)
        self.shortcuts = ShortcutRecorder(self.jobs)
        self.mouseButton = MouseButton(self.jobs)
        self.recognition = Recognition(self.jobs, self.settings, self.downloads)
        self.assistant = AssistantChoice(self.settings)
        self.voices = Voices(self.jobs, self.settings, self.service, self.downloads)
        self.knowledge = Knowledge(self.jobs, self.settings)
        self.diagnostics = Diagnostics(self.jobs, self.settings, self.service)
        self.service.dictated.connect(self.knowledge.changed)
