from skylark.assistant.tools.parameters import Monitor, Number, Parameter

SEVERAL_MONITORS = ("cursor", "all", "both")

LOOK_AFTER: dict[str, Parameter] = {
    "look_after": Monitor(
        "Also return a screenshot of this monitor, taken afterwards.", besides=SEVERAL_MONITORS
    ),
    "look_delay": Number("Seconds before that screenshot.", default=0.15, minimum=0, maximum=5),
}
