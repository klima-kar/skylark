import QtQuick
import QtQuick.Layouts

Page {
    id: p
    signal go(string id)
    readonly property var st: app.status
    readonly property var v: app.values
    readonly property color tint: !st.alive || st.paused ? theme.soft
        : st.recording ? (st.kind === "new" ? "#12A88C" : st.kind === "continue" ? "#3E8FEA" : theme.accent)
        : st.stage || st.pending ? "#8B6FE8" : theme.ink
    readonly property var ways: [v.shortcut_dictate].filter(s => s).map(s => s.split("+").join(" + "))

    // The bird: it listens with its wings.
    RowLayout {
        Layout.fillWidth: true
        Layout.topMargin: 6
        spacing: 30
        Mark {
            id: bird
            property real t: 0
            readonly property real loud: Math.min(1, (p.st.level || 0) * 3)
            Layout.preferredWidth: 132; Layout.preferredHeight: 132
            color: p.tint
            lift: p.st.recording ? (0.2 + 0.8 * loud) * Math.sin(t * 2 * Math.PI) : p.st.paused || !p.st.alive ? -0.8 : 0
            Behavior on color { ColorAnimation { duration: 200 } }
            NumberAnimation on t { running: !!p.st.recording; from: 0; to: 1; duration: 620; loops: Animation.Infinite }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                font.pixelSize: 30; font.weight: Font.DemiBold; font.letterSpacing: -0.5
                color: p.theme.ink
                text: !p.st.alive ? "Usługa nie działa" : p.st.recording ? "Mów, słucham" : p.st.paused ? "Wstrzymany"
                    : p.st.stage || p.st.pending ? "Chwila…" : "Przytrzymaj i mów"
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap; lineHeight: 1.25
                color: p.theme.soft
                text: !p.st.alive ? "Uruchom ją, żeby dyktować."
                    : p.ways.length ? "Trzymaj " + p.ways[0] + " i mów. Tekst pojawi się tam, gdzie masz kursor."
                    : "Trzymaj przycisk myszy i mów. Tekst pojawi się tam, gdzie masz kursor."
            }
            Row {
                Layout.topMargin: 10
                spacing: 8
                Btn { visible: !p.st.alive; primary: true; text: "Uruchom usługę"; onClicked: app.restart() }
                Btn {
                    visible: !!p.st.alive && !p.st.paused; primary: true
                    text: p.st.recording ? "Zakończ" : "Zacznij mówić"; onClicked: app.tell("toggle")
                }
                Btn { visible: !!p.st.alive; primary: !!p.st.paused; text: p.st.paused ? "Wznów" : "Wstrzymaj"; onClicked: app.tell("pause") }
            }
        }
    }

    Group {
        title: "Teraz"
        Setting {
            title: "Model rozpoznawania"
            note: !p.st.alive ? "" : p.st.active ? p.st.model + (p.st.active === "gpu" ? " na karcie graficznej" : " na procesorze")
                + (p.st.unload_in_s ? ", zwolni pamięć za " + Math.max(1, Math.round(p.st.unload_in_s / 60)) + " min" : "")
                : (p.st.gpu === "loading" || p.st.cpu === "loading") ? "Ładuje się…" : "Uśpiony. Załaduje się, gdy zaczniesz mówić."
            Btn { visible: !!p.st.active; text: "Zwolnij pamięć"; onClicked: app.tell("unload") }
        }
        Setting {
            title: "Asystent"
            note: !p.v.assistant_enabled ? "Wyłączony"
                : (app.models.find(m => m.id === p.v.assistant_model) || { label: p.v.assistant_model }).label
                  + (p.v.tts_enabled ? ", mówi na głos" : ", odpowiada tylko na ekranie")
            Btn { text: "Zmień"; onClicked: p.go("assistant") }
        }
    }

    Group {
        title: "Ostatnio powiedziane"
        visible: app.history.length > 0
        Repeater {
            model: app.history.slice(0, 8)
            Setting {
                required property var modelData
                note: modelData.time + (modelData.assistant ? "  polecenie dla asystenta" : "")
                title: modelData.text
                Btn { quiet: true; text: "Kopiuj"; onClicked: app.copy(modelData.text) }
            }
        }
    }
}
