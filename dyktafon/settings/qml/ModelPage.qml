import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    readonly property var ready: app.whisperModels.filter(m => m.installed)
    title: "Rozpoznawanie mowy"
    sub: "Whisper działa na tym komputerze. Nagrania nigdzie nie wychodzą."

    Group {
        title: "Gdzie liczy"
        Setting {
            title: "Sprzęt"
            note: app.gpuText
            Segments {
                options: [{ id: "auto", label: "Sam wybierz" }, { id: "gpu", label: "Karta" }, { id: "cpu", label: "Procesor" }]
                value: p.v.mode; onPicked: id => app.set("mode", id)
            }
        }
        Setting {
            visible: p.v.mode === "auto"
            title: "Zostaw wolnej pamięci karty"
            note: "Gdy gra albo inny program jej potrzebuje, mowę przejmuje procesor."
            Slide { from: 0; to: 8; step: 0.5; value: p.v.gpu_reserve_gb; show: v => v.toFixed(1).replace(".", ",") + " GB"; onMoved: v => app.set("gpu_reserve_gb", v) }
        }
        Setting {
            title: "Zwolnij pamięć po"
            note: "Tyle bez mówienia. Następnym razem model ładuje się kilka sekund, w trakcie mówienia."
            Slide { from: 1; to: 240; step: 1; value: p.v.idle_unload_minutes; show: v => v + " min"; onMoved: v => app.set("idle_unload_minutes", v) }
        }
    }

    Group {
        title: "Modele"
        Setting {
            title: "Na karcie graficznej"
            Choice { options: p.ready; value: p.v.gpu_model; onPicked: id => app.set("gpu_model", id) }
        }
        Setting {
            title: "Gdy na karcie jest mniej miejsca"
            Choice { options: p.ready; value: p.v.gpu_fallback_model; onPicked: id => app.set("gpu_fallback_model", id) }
        }
        Setting {
            title: "Na procesorze"
            note: "Najszybszy model robi tu największą różnicę."
            Choice { options: p.ready; value: p.v.cpu_model; onPicked: id => app.set("cpu_model", id) }
        }
    }

    Group {
        title: "Na dysku"
        Repeater {
            model: app.whisperModels
            Setting {
                required property var modelData
                title: modelData.label
                note: modelData.note + ", " + modelData.gb.toFixed(1).replace(".", ",") + " GB na dysku, " + modelData.vram.toFixed(1).replace(".", ",") + " GB na karcie"
                Row {
                    Text { rightPadding: 4; height: 36; verticalAlignment: Text.AlignVCenter; visible: modelData.installed; text: "Pobrany"; color: p.theme.good; font.weight: Font.DemiBold }
                    Btn {
                        visible: !modelData.installed; enabled: !app.busy[modelData.id]
                        text: app.busy[modelData.id] || "Pobierz"; onClicked: app.download("whisper", modelData.id)
                    }
                }
            }
        }
    }
}
