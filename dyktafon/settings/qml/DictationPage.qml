import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    readonly property var bad: app.status.shortcut_errors || ({})
    title: "Dyktowanie"
    sub: "Jak zaczynasz mówić i co dzieje się z tekstem."

    Group {
        title: "Skróty klawiszowe"
        Setting {
            title: "Dyktuj"; bad: !!p.bad.dictate
            note: p.bad.dictate || "Tekst wpisuje się w miejscu kursora."
            KeyCap { value: p.v.shortcut_dictate; onPicked: k => app.set("shortcut_dictate", k) }
        }
        Setting {
            title: "Nowe polecenie dla asystenta"; bad: !!p.bad.new
            note: p.bad.new || "Zaczyna nową rozmowę."
            KeyCap { value: p.v.shortcut_new; onPicked: k => app.set("shortcut_new", k) }
        }
        Setting {
            title: "Ciąg dalszy"; bad: !!p.bad.continue
            note: p.bad.continue || "Dopowiada do ostatniej rozmowy, także w trakcie pracy asystenta."
            KeyCap { value: p.v.shortcut_continue; onPicked: k => app.set("shortcut_continue", k) }
        }
        Setting {
            title: "Sposób"
            note: p.v.shortcut_hold ? "Mówisz, dopóki trzymasz klawisze." : "Pierwsze naciśnięcie zaczyna, drugie kończy."
            Segments {
                options: [{ id: "hold", label: "Przytrzymaj" }, { id: "tap", label: "Naciśnij dwa razy" }]
                value: p.v.shortcut_hold ? "hold" : "tap"; onPicked: id => app.set("shortcut_hold", id === "hold")
            }
        }
        Setting {
            title: "Przycisk myszy"
            note: "Mysz Logitech podłącza instalator (Solaar). W innej myszy przypisz boczny przycisk do któregoś z tych skrótów: Ustawienia systemowe → Mysz → dodatkowe przyciski."
        }
    }

    Group {
        title: "Przycisk myszy z klawiszem"
        Setting {
            title: "Nowe polecenie dla asystenta"
            note: "Ten klawisz trzymany razem z przyciskiem myszy."
            Segments {
                options: [{ id: "ctrl", label: "Ctrl" }, { id: "shift", label: "Shift" }, { id: "alt", label: "Alt" }]
                value: p.v.assistant_new_key; onPicked: id => app.set("assistant_new_key", id)
            }
        }
        Setting {
            title: "Ciąg dalszy"
            Segments {
                options: [{ id: "ctrl", label: "Ctrl" }, { id: "shift", label: "Shift" }, { id: "alt", label: "Alt" }]
                value: p.v.assistant_continue_key; onPicked: id => app.set("assistant_continue_key", id)
            }
        }
    }

    Group {
        title: "Tekst"
        Setting {
            title: "Język"
            Choice { options: app.languages; value: p.v.language; onPicked: id => app.set("language", id) }
        }
        Setting {
            below: true
            title: "Twoje nazwy i terminy"
            note: "Słowa, które mają być pisane dokładnie tak. Kilka–kilkanaście wystarczy."
            Chips { width: parent.width; words: p.v.vocabulary; onChanged: w => app.set("vocabulary", w) }
        }
        Setting {
            below: true
            title: "Wskazówka stylu"
            note: "Whisper naśladuje pisownię i interpunkcję tego zdania."
            Field { width: parent.width; value: p.v.prompt; onDone: t => app.set("prompt", t) }
        }
        Setting {
            title: "Pisz w trakcie mówienia"
            note: "Każda pauza kończy frazę, która od razu się wpisuje. Ze skrótem trzymanym na klawiaturze tekst czeka na puszczenie klawiszy."
            Segments {
                options: [{ id: "gpu", label: "Gdy karta graficzna" }, { id: "always", label: "Zawsze" }, { id: "never", label: "Nigdy" }]
                value: p.v.stream; onPicked: id => app.set("stream", id)
            }
        }
        Setting {
            title: "Spacja na końcu"
            note: "Następne dyktowanie doklei się bez poprawiania."
            Toggle { checked: p.v.trailing_space; onPicked: on => app.set("trailing_space", on) }
        }
    }

    Group {
        title: "Nagrywanie"
        Setting {
            title: "Dźwięk na początku i na końcu"
            Toggle { checked: p.v.sounds; onPicked: on => app.set("sounds", on) }
        }
        Setting {
            title: "Głośność dźwięków"; visible: p.v.sounds
            Slide { from: 0.05; to: 1; step: 0.05; value: p.v.sound_volume; show: v => Math.round(v * 100) + "%"; onMoved: v => app.set("sound_volume", v) }
        }
        Setting {
            title: "Najdłuższe nagranie"
            Slide { from: 30; to: 600; step: 30; value: p.v.max_record_seconds; show: v => (v / 60) + " min"; onMoved: v => app.set("max_record_seconds", v) }
        }
    }
}
