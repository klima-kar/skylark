import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    readonly property var ready: app.whisperModels.filter(m => m.installed)
    // Which jobs a model on the disk has now.
    function jobs(id) {
        var on = []
        if (v.mode !== "cpu" && v.gpu_model === id) on.push(qsTr("graphics card"))
        else if (v.mode !== "cpu" && v.gpu_fallback_model === id) on.push(qsTr("card, when it is tight"))
        if (v.mode !== "gpu" && v.cpu_model === id) on.push(qsTr("processor"))
        return on.join(" · ")
    }
    function time(m) { return !m ? qsTr("Never") : m < 60 || m % 60 ? qsTr("%1 min").arg(m) : m === 60 ? qsTr("1 hour") : qsTr("%1 hours").arg(m / 60) }
    title: qsTr("Speech recognition")
    sub: qsTr("Whisper runs on this computer. The recordings never leave it.")

    Group {
        title: qsTr("Where it runs")
        Setting {
            title: qsTr("Hardware")
            note: (app.status.active ? (app.status.active === "gpu" ? qsTr("Now: %1 on the graphics card. ") : qsTr("Now: %1 on the processor. ")).arg(app.status.model) : "") + app.gpuText
            Segments {
                options: [{ id: "auto", label: qsTr("Automatic") }, { id: "gpu", label: qsTr("Card") }, { id: "cpu", label: qsTr("Processor") }]
                value: p.v.mode; onPicked: id => app.set("mode", id)
            }
        }
        Setting {
            visible: p.v.mode === "auto"
            title: qsTr("Leave free on the card")
            note: qsTr("When a game or another program needs the memory, the processor takes over.")
            Slide { from: 0; to: 8; step: 0.5; value: p.v.gpu_reserve_gb; show: v => p.num(v, 1) + " GB"; onMoved: v => app.set("gpu_reserve_gb", v) }
        }
        Setting {
            title: qsTr("Free the memory after")
            note: qsTr("That long without speech. The next time the model takes a few seconds to load, while you speak.")
            Choice {
                options: [...new Set([5, 15, 30, 60, 120, 240, p.v.idle_unload_minutes].filter(m => m > 0))].sort((a, b) => a - b).concat(0)
                    .map(m => ({ id: "" + m, label: p.time(m) }))
                value: "" + p.v.idle_unload_minutes; onPicked: id => app.set("idle_unload_minutes", Number(id))
            }
        }
    }

    Group {
        title: qsTr("Models")
        Setting {
            visible: p.v.mode !== "cpu"
            title: qsTr("On the graphics card")
            Choice { options: p.ready; value: p.v.gpu_model; onPicked: id => app.set("gpu_model", id) }
        }
        Setting {
            visible: p.v.mode !== "cpu"
            title: qsTr("When the card has less room")
            Choice { options: p.ready; value: p.v.gpu_fallback_model; onPicked: id => app.set("gpu_fallback_model", id) }
        }
        Setting {
            visible: p.v.mode !== "gpu"
            title: qsTr("On the processor")
            note: qsTr("The fastest model makes the most difference here.")
            Choice { options: p.ready; value: p.v.cpu_model; onPicked: id => app.set("cpu_model", id) }
        }
    }

    Group {
        title: qsTr("On the disk")
        Repeater {
            model: app.whisperModels
            Setting {
                required property var modelData
                readonly property string now: p.jobs(modelData.id)
                title: modelData.label
                note: [modelData.note, qsTr("%1 GB on the disk").arg(p.num(modelData.gb, 1)), qsTr("%1 GB on the card").arg(p.num(modelData.vram, 1))].join(" · ")
                    + (modelData.installed && now ? "\n" + qsTr("In use: %1").arg(now) : "")
                Row {
                    Text {
                        height: 36; verticalAlignment: Text.AlignVCenter; visible: modelData.installed
                        text: qsTr("Downloaded"); color: p.theme.good; font.weight: Font.DemiBold
                    }
                    Btn {
                        visible: !modelData.installed; enabled: !app.busy[modelData.id]
                        text: app.busy[modelData.id] || qsTr("Download"); onClicked: app.download("whisper", modelData.id)
                    }
                }
            }
        }
    }
}
