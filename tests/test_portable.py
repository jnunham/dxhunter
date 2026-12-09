import csv
import json
import unittest
from pathlib import Path

from app.core import Catalog

APP = Path(__file__).resolve().parent.parent / "app"


class PortableCallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (APP / "cty.csv").open(encoding="utf-8") as f:
            cls.cat = Catalog(json.loads((APP / "entities.json").read_text()), csv.reader(f))

    def name(self, call):
        e = self.cat.resolve(call)
        return self.cat.names.get(e) if e else None

    def test_prefix_decides(self):
        self.assertEqual(self.name("6Y/W8ABC"), "Jamaica")
        self.assertEqual(self.name("9L/G4ABC"), "Sierra Leone")
        self.assertEqual(self.name("6Y/W8ABC/P"), "Jamaica")
        self.assertEqual(self.name("VP2V/W1AW"), self.name("VP2V1A"))
        self.assertEqual(self.name("W1AW/VP2V"), self.name("VP2V1A"))
        self.assertEqual(self.name("KH1/KH7Z"), self.name("KH1A"))

    def test_plain_suffix_keeps_home(self):
        usa = self.name("W8ABC")
        for c in ["W8ABC/P", "W8ABC/4", "W8ABC/QRP", "W8ABC/M"]:
            self.assertEqual(self.name(c), usa, c)

    def test_maritime_and_aeronautical_mobile_have_no_country(self):
        self.assertIsNone(self.cat.resolve("G4ABC/MM"))
        self.assertIsNone(self.cat.resolve("W8ABC/AM"))


if __name__ == "__main__":
    unittest.main()
