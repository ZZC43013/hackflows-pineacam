"""Offline integration checks for the local bridge, without a camera."""
import io
import json
import runpy
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]


class BridgeTest(unittest.TestCase):
    def test_http(self):
        script = ROOT / "host" / "uart2_lan.py"
        with patch.object(sys, "argv", [str(script), "192.0.2.1"]), \
             patch.object(sys, "stdin", io.StringIO("\n")):
            handler = runpy.run_path(str(script))["Handler"]
        state = handler.do_GET.__globals__
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as srv:
            state["local"] = "127.0.0.1:" + str(srv.server_port)
            origin = "http://" + state["local"]
            state["channel"] = io.BytesIO()
            state["events"].append([1, 0, "RX", "00ff"])
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                with urlopen(origin + "/", timeout=3) as page:
                    self.assertIn(b"UART2", page.read())
                for cursor, count in [(0, 1), (1, 0)]:
                    with urlopen(origin + "/events?after=" + str(cursor), timeout=3) as r:
                        self.assertEqual(len(json.load(r)["events"]), count)
                headers = {"Content-Type": "application/octet-stream"}
                with self.assertRaises(HTTPError) as exc:
                    urlopen(Request(origin + "/send", b"bad", headers), timeout=3)
                self.assertEqual(exc.exception.code, 403)
                headers["Origin"] = origin
                with urlopen(Request(origin + "/send", bytes([0, 255]), headers), timeout=3):
                    self.assertEqual(state["channel"].getvalue(), b"00ff\n")
            finally:
                srv.shutdown()
