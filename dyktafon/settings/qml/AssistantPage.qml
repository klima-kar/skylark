import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    title: "Asystent"
    sub: "Mówisz, co zrobić, a on otwiera, klika, szuka i odpowiada. Działa przez T3 Code, na Twojej subskrypcji."

    Group {
        Setting {
            title: "Asystent głosowy"
            Toggle { checked: p.v.assistant_enabled; onPicked: on => app.set("assistant_enabled", on) }
        }
    }

    Group {
        title: "Kto odpowiada"
        enabled: p.v.assistant_enabled; opacity: enabled ? 1 : 0.5
        Setting {
            title: "Dostawca"
            note: app.providerNote
            Choice { options: app.providers; value: p.v.assistant_provider; onPicked: id => app.pickProvider(id) }
        }
        Setting {
            title: "Model"
            note: "Szybki model odpowiada w kilka sekund. Trudniejsze sprawy i tak oddaje mocniejszemu."
            Choice { options: app.models; value: p.v.assistant_model; onPicked: id => app.pickModel(id) }
        }
        Repeater {
            model: app.modelOptions
            Setting {
                required property var modelData
                title: ({ effort: "Namysł", reasoningEffort: "Namysł", thought_level: "Namysł", serviceTier: "Tryb usługi", fastMode: "Szybki tryb" })[modelData.id] || modelData.label
                note: ["effort", "reasoningEffort", "thought_level"].indexOf(modelData.id) >= 0 ? "Im mniej, tym szybciej. Do głosu najlepiej mało." : ""
                Choice { width: 170; options: modelData.choices.map(o => ({ id: o.id, label: ({ none: "Żaden", minimal: "Minimalny", low: "Mało", medium: "Średnio", high: "Dużo", xhigh: "Bardzo dużo", max: "Najwięcej" })[o.id] || o.label })); value: modelData.value; onPicked: id => app.pickOption(modelData.id, id) }
            }
        }
        Setting {
            title: "Model spoza listy"
            note: "Nazwa dokładnie taka jak w T3 Code."
            Field { placeholderText: "np. claude-haiku-5-5"; onDone: t => { app.pickModel(t); clear() } }
        }
    }

    Group {
        title: "Zachowanie"
        enabled: p.v.assistant_enabled; opacity: enabled ? 1 : 0.5
        Setting {
            title: "Proste polecenia od ręki"
            note: "„Przewiń w dół”, „zamknij okno”, „ciszej” wykonuje sam program, bez czekania na model."
            Toggle { checked: p.v.quick_commands; onPicked: on => app.set("quick_commands", on) }
        }
        Setting {
            title: "Pasek na górze ekranu"
            note: "Pokazuje, co usłyszał i co właśnie robi."
            Toggle { checked: p.v.hud; onPicked: on => app.set("hud", on) }
        }
        Setting {
            title: "Czas na rozmyślenie się"
            note: "Tyle sekund masz na „Anuluj”, zanim polecenie wyjdzie."
            Slide { from: 0; to: 10; step: 1; value: p.v.assistant_confirm_seconds; show: v => v ? v + " s" : "od razu"; onMoved: v => app.set("assistant_confirm_seconds", v) }
        }
        Setting {
            below: true
            title: "Słowa z Twoich poleceń"
            note: "Pomagają, gdy asystent źle słyszy nazwy. Nazwy Twoich stron zna i bez tego."
            Chips { width: parent.width; words: p.v.assistant_vocabulary; onChanged: w => app.set("assistant_vocabulary", w) }
        }
    }

    Group {
        title: "Co o Tobie wie"
        Setting {
            title: "Opis Ciebie i Twoich komputerów"
            note: "Projekty, maszyny i nazwy, które dyktowanie przekręca. Zwykły plik tekstowy, tylko na tym komputerze."
            Btn { text: "Otwórz"; onClicked: app.open("about_me") }
        }
        Setting {
            title: "Folder asystenta"
            note: "Pod tą ścieżką T3 Code zna projekt asystenta."
            Field { value: p.v.assistant_project; font.family: app.mono; font.pixelSize: 13; onDone: t => app.set("assistant_project", t) }
        }
    }
}
