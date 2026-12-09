import unittest

from app.feeds import sender


class SenderTests(unittest.TestCase):
    def test_standard_messages(self):
        cases = {
            "CQ 6Y5XX FK18": "6Y5XX",
            "CQ DX 9L1YXX IJ38": "9L1YXX",
            "CQ POTA K1ABC FN42": "K1ABC",
            "QRZ 6Y5XX": "6Y5XX",
            "DE 9L1YXX": "9L1YXX",
            "W1AW 6Y5XX FK18": "6Y5XX",
            "W1AW 6Y5XX -12": "6Y5XX",
            "W1AW 6Y5XX R-12": "6Y5XX",
            "W1AW 6Y5XX RR73": "6Y5XX",
            "W1AW 6Y/W8ABC 73": "6Y/W8ABC",
            "W1AW <9L/G4ABC> -05": "9L/G4ABC",
        }
        for msg, want in cases.items():
            with self.subTest(msg=msg):
                self.assertEqual(sender(msg, "W8XYZ"), want)

    def test_fox_hound_multi_answer(self):
        # A DXpedition in Fox/Hound mode answers two hounds at once.
        self.assertEqual(sender("K1ABC RR73; W9XYZ <KH1/KH7Z> -08", "W8XYZ"), "KH1/KH7Z")
        self.assertEqual(sender("K1ABC RR73; W9XYZ <9L1A> -12", "W8XYZ"), "9L1A")

    def test_rejects(self):
        for msg in ["CQ", "TNX FOR QSO 73", "W1AW <...> -10", "W1AW FN42", "W1AW W8XYZ -10"]:
            with self.subTest(msg=msg):
                with self.assertRaises(ValueError):
                    sender(msg, "W8XYZ")


if __name__ == "__main__":
    unittest.main()
