import json
import sys

from gi.repository import Gio, GLib

INTERFACE = """<node><interface name="org.kde.KeyboardLayouts">
<method name="getLayoutsList"><arg direction="out" type="a(sss)"/></method>
<method name="getLayout"><arg direction="out" type="u"/></method>
</interface></node>"""
_unanswered = []


def main(names: list[str], in_use: int, silent: list[str]) -> None:
    def answer(*call):
        method, invocation = call[4], call[6]
        if method in silent:
            _unanswered.append(invocation)
        elif method == "getLayoutsList":
            listed = [(name, "Label", name) for name in names]
            invocation.return_value(GLib.Variant("(a(sss))", (listed,)))
        else:
            invocation.return_value(GLib.Variant("(u)", (in_use,)))

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.register_object("/Layouts", Gio.DBusNodeInfo.new_for_xml(INTERFACE).interfaces[0], answer)
    Gio.bus_own_name_on_connection(
        bus, "org.kde.keyboard", Gio.BusNameOwnerFlags.NONE, lambda *_: print("ready", flush=True)
    )
    GLib.MainLoop().run()


if __name__ == "__main__":
    main(*map(json.loads, sys.argv[1:]))
