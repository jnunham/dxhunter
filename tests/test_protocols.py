import asyncio
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from app.feeds import ENDPOINTS, listen_cluster
from app.reference import Nodes
from app.wavelog import synchronize
from test_hunter import http_fixture


class ReceiverDirectory(unittest.TestCase):
    def test_country_uses_displayed_prefix_and_requires_reported_grid(self):
        # RBN's URL parameter is its internal identifier, not an ADIF ID.
        directory = Nodes({"EA": "ES"})
        row = (
            '<tr class="online24h">'
            + "".join(
                "<td>" + value + "</td>"
                for value in (
                    "EA2CW",
                    "40m",
                    "IN83MG",
                    '<a href="?id_dxcc_de=98">EA</a>',
                    "EU",
                    "37",
                    "14",
                    "13 years ago",
                    "online",
                )
            )
            + "</tr>"
        )
        directory.feed(row + row.replace("EA2CW", "OTHER").replace("IN83MG", ""))
        self.assertEqual(
            directory.result,
            {
                "EA2CW": {
                    "grid": "IN83MG",
                    "country": "ES",
                    "continent": "EU",
                    "zone": "14",
                }
            },
        )


class ExportHTTP(unittest.TestCase):
    def test_export_over_http_and_station_exclusion(self):
        paths = []

        class Handler(BaseHTTPRequestHandler):
            def reply(self, value):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())

            def do_GET(self):
                paths.append(self.path)
                self.reply(http_fixture(self.path))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                paths.append((self.path, body["station_id"], body["fetchfromid"]))
                self.reply(http_fixture(self.path, body))

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                result = synchronize(
                    "http://127.0.0.1:" + str(server.server_port) + "/index.php",
                    "fixture",
                    excluded=[7],
                )
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(
            paths,
            [
                "/index.php/api/station_info/fixture",
                ("/index.php/api/get_contacts_adif", 2, 0),
                ("/index.php/api/get_contacts_adif", 2, 127),
            ],
        )
        self.assertEqual(result["qsos"], 1)
        self.assertFalse(result["awards"]["339"]["digital"])


class StreamReconnect(unittest.IsolatedAsyncioTestCase):
    async def test_reconnect_and_reauthenticate_after_eof(self):
        logins = []
        arrived = asyncio.Event()

        async def accept(reader, writer):
            try:
                writer.write(b"login: ")
                await writer.drain()
                logins.append(await reader.readline())
                if len(logins) > 1:
                    writer.write(
                        b"DX de N2CR-#:    7074.00  N1QEH          FT8    4 dB          CQ      2117Z\r\n"
                    )
                    await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(accept, "127.0.0.1", 0)
        reports = []

        def add(report):
            reports.append(report)
            arrived.set()

        async with server:
            port = server.sockets[0].getsockname()[1]
            with patch.dict(ENDPOINTS, {"RBN": ("127.0.0.1", port)}):
                cfg = {"call": "N0CALL", "cluster_login": "N0CALL-9", "feeds": ["RBN"]}
                task = asyncio.create_task(
                    listen_cluster("RBN", lambda: cfg, add, {}, lambda *a: None)
                )
                try:
                    await asyncio.wait_for(arrived.wait(), 8)
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(logins, [b"N0CALL-9\r\n"] * 2)
        self.assertEqual(reports[0]["spotter"], "N2CR")
