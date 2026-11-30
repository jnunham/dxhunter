import csv
import io
import urllib.request
from datetime import date
from html.parser import HTMLParser

from .core import GRID


def download(url, limit):
    with urllib.request.urlopen(url, timeout=35) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Reference download too large")
    return data.decode("utf-8")


class Nodes(HTMLParser):
    def __init__(self, countries):
        super().__init__()
        self.countries = countries
        self.result = {}
        self.cells = []
        self.cell = None
        self.active = False

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "tr":
            self.cells = []
            self.active = "online24h" in attr.get("class", "").split()
        if tag == "td":
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.cells.append("".join(self.cell).strip())
            self.cell = None
        if tag == "tr" and self.active and len(self.cells) == 9:
            call, _, grid, primary_prefix, cont, _, zone = self.cells[:7]
            if GRID.fullmatch(grid) and zone.isdigit():
                self.result[call.upper().rstrip("#")] = dict(
                    grid=grid.upper(),
                    continent=cont,
                    country=self.countries.get(primary_prefix.upper(), ""),
                    zone=zone,
                )


def nodes(countries):
    parser = Nodes(countries)
    parser.feed(
        download(
            "https://beta.reversebeacon.net/cont_includes/status.php?t=skt", 8_000_000
        )
    )
    if not parser.result:
        raise ValueError("RBN node directory schema unavailable")
    return parser.result


def lotw_users():
    data = download("https://lotw.arrl.org/lotw-user-activity.csv", 32_000_000)
    calls = []
    for call, day, _ in csv.reader(io.StringIO(data)):
        date.fromisoformat(day)
        calls.append(call.upper())
    if not calls:
        raise ValueError("Empty LoTW directory")
    return calls
