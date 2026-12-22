import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parent.parent))

from skylark.desktop import pages, profiles, web
from tests.temporary import InTemporaryFolder


class BrowserPages(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.replace(profiles, "STATE_DIR", self.folder / "state")

    def firefox(self) -> profiles.Profile:
        folder = self.folder / "used"
        folder.mkdir()
        ini = "[Profile0]\nPath=unused\n[Install1]\nDefault=used\n"
        (self.folder / "profiles.ini").write_text(ini)
        with closing(sqlite3.connect(folder / "places.sqlite")) as database:
            database.executescript("""
                CREATE TABLE moz_places (id, url, title, visit_count, last_visit_date, foreign_count);
                CREATE TABLE moz_bookmarks (fk, type, title);
                INSERT INTO moz_places VALUES (1, 'https://www.shop.example/', 'Shop', 9, 1e12, 1),
                    (2, 'https://shop.example/a', 'Shop a', 1, NULL, 0),
                    (3, 'https://shop.example/b', 'Shop b', 1, NULL, 0),
                    (4, 'https://shop.example/login?code=1', 'Shop login', 5, NULL, 0),
                    (5, 'https://never.example/', 'Never', 0, NULL, 0);
                INSERT INTO moz_bookmarks VALUES (1, 1, 'My shop');
            """)
        return profiles.FirefoxProfile.all_in(self.folder, "Firefox")[0]

    def chrome(self) -> profiles.Profile:
        folder = self.folder / "Default"
        folder.mkdir()
        bookmark = {"type": "url", "url": "https://wiki.example/", "name": "Team wiki"}
        tree = {"roots": {"bar": {"type": "folder", "children": [bookmark]}, "version": 1}}
        (folder / "Bookmarks").write_text(json.dumps(tree))
        return profiles.ChromeProfile.all_in(self.folder, "Chrome")[0]

    def pages_of(self, *found: profiles.Profile) -> pages.Pages:
        self.replace(pages, "every_profile", lambda: list(found))
        return pages.Pages()

    def test_history_and_bookmarks_best_first(self):
        found = self.pages_of(self.firefox(), self.chrome()).find("shop", {})
        self.assertEqual([page["title"] for page in found], ["Shop", "Shop a", "Shop b"])
        self.assertEqual(found[0]["source"], "bookmark “My shop”, Firefox")

    def test_one_time_login_addresses_are_left_out(self):
        found = self.pages_of(self.firefox()).find("shop login", {})
        self.assertNotIn("Shop login", [page["title"] for page in found])

    def test_the_users_own_addresses_come_first(self):
        known = self.pages_of(self.chrome())
        found = known.find("wiki", {"Wiki": "https://own.example/"})
        self.assertEqual([page["url"] for page in found], ["https://own.example/", "https://wiki.example/"])
        self.assertEqual(known.find("wiki", {}, history=False), [])
        self.assertTrue(known.knows_host("https://www.wiki.example/page"))

    def test_a_misheard_name(self):
        self.assertEqual(self.pages_of(self.chrome()).find("wikki", {})[0]["title"], "Team wiki")

    def test_a_broken_file_keeps_the_earlier_pages(self):
        profile = self.firefox()
        known = self.pages_of(profile)
        before = known.all()
        (profile.folder / "places.sqlite").write_text("half written")
        known._read(profile)
        self.assertEqual(known.all(), before)

    def test_only_a_clear_winner_opens_by_itself(self):
        def page(url: str, score: float) -> dict:
            return {"url": url, "score": score}

        best, same_site = page("https://a.example/", 1.0), page("https://a.example/x", 1.0)
        self.assertTrue(web._clearly_wins([best, same_site, page("https://b.example/", 0.85)]))
        self.assertFalse(web._clearly_wins([best, same_site, page("https://b.example/", 0.95)]))
        self.assertFalse(web._clearly_wins([page("https://a.example/", 0.8)]) or web._clearly_wins([]))


if __name__ == "__main__":
    unittest.main()
