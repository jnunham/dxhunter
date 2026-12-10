from ipaddress import IPv4Address
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import modes
from .core import BANDS, CALL, DEFAULT, GRID, PROFILES, SOURCES


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Filters(Model):
    profile: str = DEFAULT["profile"]
    bands: list[str] = DEFAULT["bands"]
    modes: list[str] = DEFAULT["modes"]
    sources: list[str] = SOURCES
    age: int = Field(600, ge=15, le=3600)
    snr: int | None = Field(None, ge=-60, le=100)
    radius: float | None = Field(None, gt=0, le=20100)
    lotw: bool = False
    # DX cluster spots from people (location unknown) ignore receiver filters.
    cluster_any: bool = True
    regions: list[str] = []
    countries: list[str] = []
    continents: list[str] = []
    zones: list[str] = []
    allow: list[str] = []
    block: list[str] = []

    @field_validator("profile")
    @classmethod
    def profile_valid(cls, v):
        if v not in PROFILES:
            raise ValueError("Unknown hunting profile")
        return v

    @field_validator(
        "bands",
        "sources",
        "modes",
        "regions",
        "countries",
        "continents",
        "zones",
        "allow",
        "block",
    )
    @classmethod
    def list_valid(cls, v, info):
        if len(v) > 500 or any(len(i) > 32 for i in v):
            raise ValueError("Filter list too long")
        allowed = {"bands": BANDS, "sources": SOURCES}
        if info.field_name in allowed and set(v) - set(allowed[info.field_name]):
            raise ValueError("Unknown option")
        if info.field_name == "modes":
            # Older settings used e.g. "PSK31"; map every spelling to one name.
            names = [modes.canonical(m) for m in v]
            if None in names:
                raise ValueError("Unknown mode")
            v = names
        return list(dict.fromkeys(v))


class ReceiverLocation(Model):
    grid: str
    region: str = Field("", max_length=12)
    country: str = Field("", max_length=2)
    continent: str = Field("", max_length=2)
    zone: str = Field("", pattern=r"^(?:[1-9]|[1-3][0-9]|40)?$")

    @field_validator("grid")
    @classmethod
    def verified_grid(cls, v):
        if not GRID.fullmatch(v):
            raise ValueError("Invalid receiver locator")
        return v.upper()


class Station(Model):
    call: str = ""
    cluster_login: str = Field("", pattern=r"^(?:[A-Z0-9/]{3,18}(?:-[0-9]{1,2})?)?$")
    cluster_host: str = Field("", pattern=r"^[A-Za-z0-9.-]{0,253}$")
    cluster_port: int = Field(8000, ge=1, le=65535)
    grid: str = ""
    # Where your log comes from: Wavelog, LoTW, an ADIF file, or nothing.
    logbook: str = Field("wavelog", pattern=r"^(wavelog|lotw|adif|none)$")
    lotw_user: str = Field("", max_length=64, pattern=r"^[A-Za-z0-9/._@-]*$")
    url: str = ""
    extra: list[int] = []
    excluded: list[int] = []
    wsjt_ip: str = ""
    wsjt_group: str = ""
    wsjt_iface: str = ""
    feeds: list[str] = SOURCES
    # Look up where US DX cluster spotters are (callook.info, FCC data).
    locate_spotters: bool = True
    receivers: dict[str, ReceiverLocation] = {}
    overrides: dict[str, int] = {}

    @field_validator("call")
    @classmethod
    def valid_call(cls, v):
        v = v.strip().upper()
        if v and not CALL.fullmatch(v):
            raise ValueError("Invalid callsign")
        return v

    @field_validator("grid")
    @classmethod
    def valid_grid(cls, v):
        if v and not GRID.fullmatch(v):
            raise ValueError("Invalid home grid")
        return v.upper()

    @field_validator("url")
    @classmethod
    def valid_url(cls, v):
        v = v.strip()
        if not v:
            return ""
        u = urlsplit(v)
        if (
            u.scheme not in ("http", "https")
            or not u.hostname
            or u.username
            or u.password
            or u.query
            or u.fragment
        ):
            raise ValueError("Expected Wavelog base URL")
        return v.rstrip("/")

    @field_validator("wsjt_ip", "wsjt_iface")
    @classmethod
    def valid_ip(cls, v):
        return str(IPv4Address(v.strip())) if v.strip() else ""

    @field_validator("wsjt_group")
    @classmethod
    def valid_group(cls, v):
        if not v.strip():
            return ""
        group = IPv4Address(v.strip())
        if not group.is_multicast:
            raise ValueError("WSJT-X multicast group must be 224.0.0.0-239.255.255.255")
        return str(group)

    @field_validator("feeds")
    @classmethod
    def valid_feeds(cls, v):
        if set(v) - set(SOURCES):
            raise ValueError("Unknown source")
        return v


class StationUpdate(Model):
    station: Station
    key: str = Field("", max_length=512)
    lotw_password: str = Field("", max_length=256)


class DxpedSource(Model):
    """Where to read the DXpedition list (DX Needed's DX Hunter link)."""

    url: str = Field("", max_length=500)
    key: str = Field("", max_length=200)


class Preset(Model):
    name: str = Field(min_length=1, max_length=64)
    filters: Filters


class Account(Model):
    username: str = Field("admin", pattern=r"^[A-Za-z0-9._-]{1,32}$")
    password: str = Field(min_length=10, max_length=256)


class Setup(Model):
    """Everything the first-launch wizard collects, saved in one step."""

    account: Account | None = None
    station: Station
    key: str = Field("", max_length=512)
    lotw_password: str = Field("", max_length=256)
    filters: Filters

    @field_validator("station")
    @classmethod
    def needs_call(cls, v):
        if not v.call:
            raise ValueError("Enter your callsign")
        if not v.grid:
            raise ValueError("Enter your Maidenhead grid square")
        return v


class LotwTest(Model):
    user: str = Field(min_length=1, max_length=64)
    password: str = Field("", max_length=256)


class WavelogTest(Model):
    url: str = Field(min_length=1, max_length=500)
    key: str = Field("", max_length=512)
