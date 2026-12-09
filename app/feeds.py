"""Receive-only cluster and WSJT-X adapters."""

import asyncio
import random
import re
import socket
import struct
import time

from .core import CALL, GRID
from . import modes

LINE = re.compile(
    r"^DX de ([A-Z0-9/#-]+):?\s+(\d+(?:\.\d+)?)\s+([A-Z0-9/]+)\s+(.*?)\s*(\d{4})Z(?:\s+.*)?$",
    re.I,
)
SNR = re.compile(r"([+-]?\d+)\s*dB\b", re.I)
# Fixed public endpoints. The traditional DX cluster is chosen by the user
# (host and port in Station settings), so it is not listed here.
ENDPOINTS = {
    "RBN": ("telnet.reversebeacon.net", 7001),
}
CLUSTERS = [
    # Suggestions shown in the setup wizard. Any DXSpider/AR-Cluster/CC
    # Cluster telnet node that sends standard "DX de" lines works.
    dict(name="WA9PIE-2", host="hrd.wa9pie.net", port=8000),
]


def address(source, cfg):
    if source in ENDPOINTS:
        return ENDPOINTS[source]
    host = cfg.get("cluster_host", "")
    return (host, int(cfg.get("cluster_port") or 0)) if host else None


def login_for(cfg):
    return cfg.get("cluster_login") or cfg.get("call") or ""


def timestamp(seconds, now):
    day = now - now % 86400
    stamp = day + seconds
    return stamp - 86400 if stamp > now + 60 else stamp


def cluster(line, source, now):
    m = LINE.fullmatch(line.strip(" \r\n\t\a"))
    if not m or not CALL.fullmatch(m[3].upper()):
        return None
    hh, mm = int(m[5][:2]), int(m[5][2:])
    if hh > 23 or mm > 59:
        return None
    snr = SNR.search(m[4])
    khz = float(m[2])
    # The comment usually names the mode (RBN always does). If not, guess
    # from where on the band it is and mark the guess.
    mode = modes.from_comment(m[4])
    guessed = mode is None and modes.from_frequency(khz)
    return dict(
        call=m[3].upper(),
        khz=khz,
        mode=mode or guessed or "Unknown",
        mode_est=bool(guessed),
        snr=int(snr[1]) if snr else None,
        spotter=m[1].upper().removesuffix("-#").rstrip("#"),
        source=source,
        time=timestamp(hh * 3600 + mm * 60, now),
        grid="",
    )


async def listen_cluster(source, settings, add, state, drop):
    backoff = 2
    while True:
        writer = None
        try:
            cfg = settings()
            target = address(source, cfg)
            login = login_for(cfg)
            if source not in cfg["feeds"]:
                state[source] = "Disabled"
                await asyncio.sleep(2)
                continue
            if not login or not target:
                state[source] = "Awaiting setup"
                await asyncio.sleep(2)
                continue
            state[source] = "Connecting"
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(*target), 15
            )
            # Cluster nodes prompt without a trailing newline.
            prompt = b""
            async with asyncio.timeout(30):
                while not re.search(rb"(?:call|callsign|login)\s*:\s*$", prompt, re.I):
                    chunk = await reader.read(512)
                    if not chunk:
                        raise ConnectionError()
                    prompt = (prompt + chunk)[-4096:]
            writer.write((login + "\r\n").encode("ascii"))
            await writer.drain()
            state[source] = "Logged in · waiting for spots"

            def unchanged():
                now = settings()
                return (
                    source in now["feeds"]
                    and login == login_for(now)
                    and target == address(source, now)
                )

            while unchanged():
                line = await asyncio.wait_for(reader.readline(), 180)
                if not line:
                    raise ConnectionError()
                message = line.decode("ascii", "replace").strip()
                if message.upper().startswith("DX DE "):
                    s = cluster(message, source, time.time())
                    if s:
                        add(s)
                        state[source] = "Receiving"
                        backoff = 2
                    else:
                        drop(source, "Unrecognized cluster line", message[:150])
        except (OSError, TimeoutError, ValueError, asyncio.IncompleteReadError) as exc:
            state[source] = "Reconnecting · " + type(exc).__name__
        finally:
            if writer:
                writer.close()
        await asyncio.sleep(backoff + random.random())
        backoff = min(backoff * 2, 90)


def udp_socket(port, group="", iface=""):
    """UDP socket for WSJT-X: plain unicast, or joined to a multicast group.

    Address reuse lets DX Hunter share a multicast group and port with
    GridTracker, JTAlert, etc. on the same machine.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if group and hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind(("", port))
        if group:
            mreq = socket.inet_aton(group) + socket.inet_aton(iface or "0.0.0.0")
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        sock.setblocking(False)
        return sock
    except OSError:
        sock.close()
        raise


def sender(message, own=""):
    """The callsign that transmitted a WSJT-X decode, or ValueError.

    Handles:
      CQ [DX|NA|POTA|...] CALL [GRID]     -> CALL   (also QRZ, DE CALL)
      TO FROM [GRID|REPORT|RR73|73]       -> FROM
      H1 RR73; H2 <FOX> REPORT            -> FOX    (DXpedition Fox/Hound:
                                                    one transmission works
                                                    two hounds at once)
    Compound and hashed calls (<KH1/KH7Z>) have the brackets removed.
    """
    words = message.upper().replace("<", "").replace(">", "").split()
    if len(words) < 2:
        raise ValueError("Unrecognized message")
    if len(words) >= 4 and words[1].endswith(";"):
        # Fox/Hound multi-answer: "K1ABC RR73; W9XYZ <KH1/KH7Z> -08".
        dx, first = words[3], words[2]
    else:
        dx, first = words[1], words[0]
        if first in {"CQ", "QRZ"} and not CALL.fullmatch(dx) and len(words) >= 3:
            dx = words[2]
    if dx == "..." or not CALL.fullmatch(dx) or GRID.fullmatch(dx) or dx == own:
        raise ValueError("No decoded DX callsign")
    if not (first in {"CQ", "QRZ", "DE"} or CALL.fullmatch(first)):
        raise ValueError("Nonstandard message")
    return dx


class Packet:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def read(self, fmt):
        fmt = ">" + fmt
        result = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += struct.calcsize(fmt)
        return result[0] if len(result) == 1 else result

    def string(self):
        n = self.read("I")
        if n == 0xFFFFFFFF:
            return ""
        if n > len(self.data) - self.pos:
            raise ValueError("Truncated string")
        self.pos += n
        return self.data[self.pos - n : self.pos].decode("utf-8")


class Receiver(asyncio.DatagramProtocol):
    def __init__(self, settings, add, state, drop, logged=None):
        self.settings, self.add, self.state, self.drop = settings, add, state, drop
        self.logged = logged  # called with the ADIF text of each QSO you log
        self.sessions = {}
        self.senders = {}
        self.closed = asyncio.Event()

    def connection_lost(self, exc):
        self.closed.set()

    def datagram_received(self, data, addr):
        cfg = self.settings()
        if "WSJT-X" not in cfg["feeds"]:
            return
        # A blank sender address accepts any WSJT-X that reports your callsign.
        if cfg["wsjt_ip"] and addr[0] != cfg["wsjt_ip"]:
            self.drop("WSJT-X", "Unconfigured sender IP", addr[0])
            return
        self.senders[addr[0]] = time.time()
        message = ""
        try:
            p = Packet(data)
            magic, schema, kind = p.read("III")
            if magic != 0xADBCCBDA or schema not in (2, 3):
                raise ValueError("Unsupported WSJT-X header")
            key = (addr, p.string())
            now = time.time()
            if kind == 12:
                # "Logged ADIF": WSJT-X sends the record of each QSO you log.
                if self.logged:
                    self.logged(p.string())
                return
            if kind == 1:
                hz, mode = p.read("Q"), p.string()
                for _ in range(3):
                    p.string()
                p.read("???II")
                call, grid = p.string().upper(), p.string().upper()
                if len(self.sessions) >= 64:
                    self.sessions.clear()
                self.sessions[key] = (now, hz, call, grid, mode)
                self.state["WSJT-X"] = "Status received"
            elif kind == 2:
                fresh, ms, snr, dt, offset = p.read("?IidI")
                marker, message = p.string(), p.string()
                low = p.read("?") if p.pos < len(data) else False
                replay = p.read("?") if p.pos < len(data) else False
                if not fresh or low or replay:
                    raise ValueError("Replay or low confidence")
                status = self.sessions.get(key)
                if not status or now - status[0] > 900:
                    raise ValueError("Awaiting matching Status")
                _, hz, call, grid, _ = status
                if call != cfg["call"]:
                    raise ValueError("Different station callsign")
                # The decode's marker says FT8 / FT4; for the other modes use
                # the mode WSJT-X reported in its last Status message.
                mode = {"~": "FT8", "+": "FT4"}.get(marker) or modes.canonical(
                    status[4]
                )
                if not mode:
                    raise ValueError("Unsupported decode mode")
                dx = sender(message, call)
                if ms >= 86400000 or not hz:
                    raise ValueError("Invalid decode time or dial")
                self.add(
                    dict(
                        call=dx,
                        spotter=call,
                        grid=grid if GRID.fullmatch(grid) else cfg["grid"],
                        khz=(hz + offset) / 1000,
                        mode=mode,
                        source="WSJT-X",
                        snr=snr,
                        time=timestamp(ms / 1000, now),
                    )
                )
                self.state["WSJT-X"] = "Receiving"
        except (ValueError, struct.error, UnicodeError) as exc:
            # Keep the decoded text with the reason, so Inspect › rejected
            # messages shows exactly which decode was set aside and why.
            self.drop(
                "WSJT-X",
                str(exc) if type(exc) is ValueError else "Malformed packet",
                f"{addr[0]}: {message}" if message else addr[0],
            )
