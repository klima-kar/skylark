from skylark.assistant.tools.exchange import ask
from skylark.assistant.tools.parameters import Choice, Number
from skylark.assistant.tools.tool import Effect, tool


@tool(
    "Sound",
    "The computer's volume (louder and quieter: by percent, 10 when missing; volume: to percent) and "
    "whatever is playing, in any player or browser. Returns the state afterwards.",
    Effect.CAN_BE_UNDONE,
    action=Choice(
        options=("pause", "play", "next", "previous", "louder", "quieter", "volume", "mute", "unmute"),
        required=True,
    ),
    percent=Number(minimum=0, maximum=100),
)
def sound(action: str, percent: float | None) -> str:
    amount = None if percent is None else round(percent)
    return f"ok, {ask({'cmd': 'sound', 'action': action, 'percent': amount})['state']}"


@tool(
    "The assistant's voice",
    "How you sound: speed (1 is normal) and volume (0.1 to 1). Without arguments: what they are now.",
    Effect.CAN_BE_UNDONE,
    speed=Number(minimum=0.75, maximum=3),
    volume=Number(minimum=0.1, maximum=1),
)
def voice(speed: float | None, volume: float | None) -> str:
    now = ask({"cmd": "voice", "speed": speed, "volume": volume})
    return f"ok, speed {now['speed']:g}, volume {now['volume']:g}"
