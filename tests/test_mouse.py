"""The optional Logitech button, with a Solaar of our own: python3 -m unittest discover -s tests"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
from skylark import config  # noqa: E402
from skylark.commands import runner as local  # noqa: E402
from skylark.input import solaar as mouse  # noqa: E402

SHOW = """solaar version 1.1.20

Bolt Receiver
  Device path  : /dev/hidraw16
  Has 2 paired device(s) out of a maximum of 6.

  1: MX Keys
     Codename     : MX Keys
     Kind         : keyboard
     Has 1 reprogrammable keys:
         0: Host Switch Channel 1     , default: Host Switch Channel 1       => Host Switch Channel 1
             nonstandard, divertable, persistently_divertable, pos:0, group:0

  2: MX Master 3S
     Codename     : MX Master 3S
     Kind         : mouse
     Has 3 reprogrammable keys:
         0: Left Button               , default: Left Click                  => Left Click
             analytics_key_events, reprogrammable, mse, pos:0, group:1, group mask:g1
             reporting: default
         1: Smart Shift               , default: Smart Shift                 => Smart Shift
             analytics_key_events, persistently_divertable, divertable, reprogrammable, mse, pos:0, group:2
             reporting: default
         2: Virtual Gesture Button    , default: Virtual Gesture Button      => Virtual Gesture Button
             force_raw_xy, raw_xy, virtual, divertable, pos:0, group:3, group mask:empty
             reporting: default

MX Vertical Wireless Mouse
     Codename     : MX Vertical
     Kind         : mouse
     Has 1 reprogrammable keys:
         5: DPI Switch                , default: Dpi Switch                  => Dpi Switch
             analytics_key_events, raw_xy, persistently_divertable, divertable, reprogrammable, mse, pos:0
             reporting: ['diverted']
"""
OWN = """%YAML 1.3
---
- Key: [Back Button, pressed]
- Execute: [playerctl, play-pause]
...
"""


class Mouse(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "show.txt").write_text(SHOW)
        for name, body in (("solaar", f'if [ "$1" = show ]; then cat "{self.dir}/show.txt"; else echo "$*" >> "{self.dir}/calls"; fi'),
                           ("systemctl", "exit 0")):
            (self.dir / name).write_text(f"#!/bin/sh\n{body}\n")
            (self.dir / name).chmod(0o755)
        self.rules = self.dir / "config/solaar/rules.yaml"
        for p in (mock.patch.object(mouse, "RULES", self.rules), mock.patch.dict(os.environ, PATH=f"{self.dir}:/usr/bin:/bin")):
            p.start()
            self.addCleanup(p.stop)

    def calls(self) -> list[str]:
        return (self.dir / "calls").read_text().splitlines()

    def test_the_buttons_it_can_have(self):
        self.assertEqual(mouse.buttons(), [("MX Master 3S", "Smart Shift"), ("MX Vertical", "DPI Switch")])

    def test_connect_twice_and_disconnect_keep_the_users_rules(self):
        self.rules.parent.mkdir(parents=True)
        self.rules.write_text(OWN)
        mouse.connect("MX Vertical", "DPI Switch")
        self.assertEqual(self.rules.with_name("rules.yaml.bak").read_text(), OWN)
        mouse.connect("MX Master 3S", "Smart Shift")
        self.assertEqual(mouse.button(), "Smart Shift")
        text = self.rules.read_text()
        self.assertEqual((text.count("skylark\" press"), text.count("skylark\" release"), text.count("playerctl")), (1, 1, 1))
        self.assertNotIn("DPI Switch", text)
        mouse.disconnect()
        self.assertEqual((mouse.button(), self.rules.read_text()), ("", OWN))
        self.assertEqual(self.calls()[-1], "config MX Master 3S divert-keys Smart Shift Regular")

    def test_the_rules_are_yaml_solaar_can_read(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("no yaml")
        mouse.connect("MX Vertical", "DPI Switch")
        rules = list(yaml.safe_load_all(self.rules.read_text().replace("%YAML 1.3\n", "")))
        self.assertEqual([r[0]["Key"] for r in rules], [["DPI Switch", "pressed"], ["DPI Switch", "released"]])
        self.assertEqual(rules[0][1]["Execute"], ["sh", "-c", 'exec "$HOME/.local/bin/skylark" press'])

    def test_a_name_that_would_break_the_rules(self):
        self.assertRaises(ValueError, mouse.connect, "MX Vertical", "x, pressed]\n- Execute: [rm")
        self.assertFalse(self.rules.exists())

    def test_nothing_without_solaar(self):
        (self.dir / "solaar").unlink()
        with mock.patch.dict(os.environ, PATH=str(self.dir)):
            self.assertEqual((mouse.installed(), mouse.button()), (False, ""))
            mouse.disconnect()
        self.assertFalse(self.rules.exists())


class Search(unittest.TestCase):
    def test_the_engine_is_a_setting(self):
        for engine, address in (("google", "https://www.google.com/search?q=a+b"), ("duckduckgo", "https://duckduckgo.com/?q=a+b"),
                                ("https://search.example/?s=", "https://search.example/?s=a+b")):
            opened = []
            me = local.Local(SimpleNamespace(open_url=opened.append), None, config.Config(search_engine=engine), None)
            me._search({"where": "web", "query": "a b"})
            me._search({"where": "youtube", "query": "a b"})
            self.assertEqual(opened, [address, "https://www.youtube.com/results?search_query=a+b"])
