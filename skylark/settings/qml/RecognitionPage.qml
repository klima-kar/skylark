import QtQuick

Page {
    id: page

    readonly property var downloadedModels: recognition.models.filter(model => model.installed)
    readonly property bool usesCard: settings.values.mode !== "cpu"
    readonly property bool usesProcessor: settings.values.mode !== "gpu"

    function hardware() {
        const active = service.status.active;
        if (!active)
            return recognition.graphicsCard;
        const now = active === "gpu"
            ? qsTr("Now: %1 on the graphics card. ")
            : qsTr("Now: %1 on the processor. ");
        return now.arg(service.status.model) + recognition.graphicsCard;
    }

    function idleTimes() {
        const offered = new Set([5, 15, 30, 60, 120, 240, settings.values.idle_unload_minutes]);
        const ascending = [...offered].filter(minutes => minutes > 0).sort((a, b) => a - b);
        return [...ascending, 0].map(minutes => ({ id: String(minutes), label: idleTime(minutes) }));
    }

    function idleTime(minutes) {
        if (!minutes)
            return qsTr("Never");
        if (minutes % 60)
            return qsTr("%1 min").arg(minutes);
        return minutes === 60 ? qsTr("1 hour") : qsTr("%1 hours").arg(minutes / 60);
    }

    title: qsTr("Speech recognition")
    subtitle: qsTr("Whisper runs on this computer. The recordings never leave it.")

    Group {
        title: qsTr("Where it runs")

        SegmentsSetting {
            name: "mode"
            title: qsTr("Hardware")
            note: page.hardware()
            options: [
                { id: "auto", label: qsTr("Automatic") },
                { id: "gpu", label: qsTr("Card") },
                { id: "cpu", label: qsTr("Processor") }
            ]
        }

        SliderSetting {
            visible: settings.values.mode === "auto"
            name: "gpu_reserve_gb"
            title: qsTr("Leave free on the card")
            note: qsTr("When a game or another program needs the memory, the processor takes over.")
            from: 0
            to: 8
            step: 0.5
            format: gigabytes => page.decimal(gigabytes, 1) + " GB"
        }

        ChoiceSetting {
            name: "idle_unload_minutes"
            title: qsTr("Free the memory after")
            note: qsTr("That long without speech. Never: the model is always ready, and gives way only to games and other work on the card.")
            options: page.idleTimes()
        }
    }

    Group {
        title: qsTr("Models")

        ChoiceSetting {
            visible: page.usesCard
            name: "gpu_model"
            title: qsTr("On the graphics card")
            options: page.downloadedModels
        }

        ChoiceSetting {
            visible: page.usesCard
            name: "gpu_fallback_model"
            title: qsTr("When the card has less room")
            options: page.downloadedModels
        }

        ChoiceSetting {
            visible: page.usesProcessor
            name: "cpu_model"
            title: qsTr("On the processor")
            note: qsTr("The fastest model makes the most difference here.")
            options: page.downloadedModels
        }
    }

    Group {
        title: qsTr("On the disk")

        Repeater {
            model: recognition.models

            WhisperModelSetting {
                required property var modelData

                model: modelData
                diskSize: page.decimal(modelData.diskGb, 1)
                cardMemory: page.decimal(modelData.cardGb, 1)
                usedOnCard: page.usesCard
                usedOnProcessor: page.usesProcessor
            }
        }
    }
}
