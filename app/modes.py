"""Amateur radio modes: the names DX Hunter filters on, how to recognise them
in spot comments, logs and WSJT-X, and a best guess from the frequency when
a spot doesn't say."""

import re

# Shown in this order, in these groups, in the filters.
GROUPS = {
    "CW": ["CW"],
    "Phone": ["SSB", "AM", "FM", "Digital voice"],
    "WSJT-X modes": ["FT8", "FT4", "JT65", "JT9", "Q65", "MSK144", "FST4", "JT4"],
    "Other digital": [
        "RTTY",
        "PSK",
        "JS8",
        "Olivia",
        "Contestia",
        "MFSK",
        "Hell",
        "Domino",
        "Thor",
        "VarAC",
        "Packet",
        "PACTOR",
    ],
    "Image": ["SSTV", "Fax"],
    "Other": ["Unknown"],
}
ALL = [m for ms in GROUPS.values() for m in ms]

# Where spots of each kind can come from. RBN skimmers are decoders: they
# hear CW, RTTY, FT8 and FT4, never voice. Phone (and image) spots only
# arrive when a person spots them on a DX cluster.
FROM = {
    "CW": "RBN skimmers and the DX cluster",
    "Phone": "the DX cluster only: RBN skimmers can't decode voice, so these are people spotting what they hear",
    "WSJT-X modes": "your WSJT-X, RBN (FT8 and FT4) and the DX cluster",
    "Other digital": "RBN (RTTY) and the DX cluster",
    "Image": "the DX cluster only",
    "Other": "any source, when the spot doesn't say which mode",
}
NEEDS_CLUSTER = {"Phone", "Image"}
GROUP_OF = {m: g for g, ms in GROUPS.items() for m in ms}
# Modes whose reports are WSJT-X style SNR (-24 .. +10 dB in 2500 Hz).
WEAK_SIGNAL = set(GROUPS["WSJT-X modes"])
# Count for the Digital DXCC hunt. (Image modes and digital voice don't.)
DIGITAL = WEAK_SIGNAL | set(GROUPS["Other digital"])

# Spelling in spot comments, logs (ADIF MODE / SUBMODE) and WSJT-X -> name above.
ALIASES = {
    "CW": "CW",
    "SSB": "SSB",
    "USB": "SSB",
    "LSB": "SSB",
    "PHONE": "SSB",
    "AM": "AM",
    "FM": "FM",
    "DIGITALVOICE": "Digital voice",
    "DV": "Digital voice",
    "DSTAR": "Digital voice",
    "D-STAR": "Digital voice",
    "C4FM": "Digital voice",
    "DMR": "Digital voice",
    "FREEDV": "Digital voice",
    "M17": "Digital voice",
    "FT8": "FT8",
    "FT4": "FT4",
    "JT65": "JT65",
    "JT65A": "JT65",
    "JT65B": "JT65",
    "JT65C": "JT65",
    "JT9": "JT9",
    "Q65": "Q65",
    "MSK144": "MSK144",
    "FST4": "FST4",
    "JT4": "JT4",
    "RTTY": "RTTY",
    "BPSK": "PSK",
    "PSK": "PSK",
    "PSK31": "PSK",
    "PSK63": "PSK",
    "PSK125": "PSK",
    "BPSK31": "PSK",
    "BPSK63": "PSK",
    "QPSK31": "PSK",
    "JS8": "JS8",
    "JS8CALL": "JS8",
    "OLIVIA": "Olivia",
    "CONTESTI": "Contestia",
    "CONTESTIA": "Contestia",
    "MFSK": "MFSK",
    "MFSK16": "MFSK",
    "HELL": "Hell",
    "FELDHELL": "Hell",
    "FMHELL": "Hell",
    "DOMINO": "Domino",
    "DOMINOEX": "Domino",
    "THOR": "Thor",
    "VARAC": "VarAC",
    "VARA": "VarAC",
    "PKT": "Packet",
    "PACKET": "Packet",
    "PACTOR": "PACTOR",
    "SSTV": "SSTV",
    "FAX": "Fax",
    "HFAX": "Fax",
}
_WORD = re.compile(r"[A-Z0-9-]+")


def canonical(name):
    """Mode name from any common spelling, or None if it isn't one we know.
    Also accepts names already in canonical form ("Digital voice")."""
    if name in GROUP_OF:
        return name
    return ALIASES.get((name or "").strip().upper().replace(" ", ""))


def from_adif(mode, submode=""):
    """ADIF puts FT4, JS8, Q65 and others as SUBMODE of MFSK, PSK31 of PSK..."""
    return canonical(submode) or canonical(mode) or "Unknown"


# DXpeditions in Fox/Hound (or SuperFox) mode are FT8, wherever they are.
_FOX = re.compile(r"(?<![A-Z0-9])(?:F/H|FH|FOX/HOUND|FOX|HOUND|SUPER ?FOX)(?![A-Z0-9])")


def from_comment(text):
    """First mode named in a DX cluster / RBN comment, or None."""
    if _FOX.search((text or "").upper()):
        return "FT8"
    for word in _WORD.findall((text or "").upper()):
        m = ALIASES.get(word)
        if m:
            return m
    return None


# Calling frequencies (dial kHz, +3 kHz audio passband) where the mode is
# almost certain even without a comment.
_DIALS = {
    "FT8": [1840, 3573, 5357, 7074, 10136, 14074, 18100, 21074, 24915, 28074, 50313, 50323, 144174],
    "FT4": [3575, 7047.5, 10140, 14080, 18104, 21140, 24919, 28180, 50318],
    "JS8": [3578, 7078, 10130, 14078, 18104.6, 21078, 24922, 28078],
}
# Band-plan segments (kHz) by mode. Rough and IARU/US-common; a guess only.
# Data sub-bands are left out: many modes share them, so no guess beats a wrong one.
_SEGMENTS = [
    (1800, 1838, "CW"),
    (1843, 2000, "SSB"),
    (3500, 3570, "CW"),
    (3600, 4000, "SSB"),
    (5330, 5410, "SSB"),
    (7000, 7040, "CW"),
    (7060, 7300, "SSB"),
    (10100, 10130, "CW"),
    (14000, 14070, "CW"),
    (14101, 14350, "SSB"),
    (18068, 18095, "CW"),
    (18110, 18168, "SSB"),
    (21000, 21070, "CW"),
    (21150, 21450, "SSB"),
    (24890, 24915, "CW"),
    (24930, 24990, "SSB"),
    (28000, 28070, "CW"),
    (28300, 29500, "SSB"),
    (29500, 29700, "FM"),
    (50000, 50100, "CW"),
    (50100, 50300, "SSB"),
    (51000, 54000, "FM"),
]


def from_frequency(khz):
    """Best guess at the mode from where on the band the spot is, or None."""
    for mode, dials in _DIALS.items():
        if any(d <= khz <= d + 3 for d in dials):
            return mode
    for lo, hi, mode in _SEGMENTS:
        if lo <= khz < hi:
            return mode
    return None
