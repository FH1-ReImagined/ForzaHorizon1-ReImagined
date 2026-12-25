"""Loopback HTTP fixture for the real game-side festival client."""
import json
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status = 200
        delta = 0
        if self.path == "/challenges/progress":
            self.server.playlists += 1
            assert self.headers["X-Forza-Auth"] == "test-fixture"
            if self.server.playlists != 2:
                data = {"player": {"gift": {"finished": 1, "sent": None}}, "gift": {"credits": 5000, "after": 3}, "sets": [{"kind": "weekly", "ends": 2000000000, "objectives": [
                    {"title": "Win races", "type": "race", "id": "weekly.0", "progress": 2, "target": 5}]}]}
                if self.server.playlists == 3:
                    data["sets"][0]["objectives"] *= 2
                elif self.server.playlists == 5:
                    data["sets"][0]["ends"] = -1
            else:
                status, data = 403, {}
        else:
            assert "X-Forza-Auth" not in self.headers
            if self.path == "/leaderboards":
                self.server.catalogs += 1
                data = {"boards": [{"id": "event-199", "name": "Red Rock", "typeName": "Race",
                                    "players": 4}]}
                if self.server.catalogs == 3:
                    data["boards"] *= 2
            else:
                slug = self.path.removeprefix("/leaderboards/").removesuffix("?limit=100")
                assert self.path == f"/leaderboards/{slug}?limit=100"
                data = {"id": slug, "rows": []}
                if slug == "event-199":
                    data["rows"].append({"rank": 1, "gamertag": "Driver", "display": "1:24.000",
                                         "car": "Ferrari", "class": "S"})
                elif slug == "wrong-id":
                    data["id"] = "another-event"
                elif slug == "bad-status":
                    self.wfile.write(b"HTTP/1.0 2000 OK\r\n\r\n" + json.dumps(data).encode())
                    return
                elif slug == "truncated":
                    delta = 100
                elif slug == "broken":
                    data["rows"] = [1]
                elif slug == "missing":
                    status = 404
                elif slug == "slow-selection":
                    self.server.slow_received.with_suffix(".selection").touch()
                    time.sleep(4)
                elif slug == "slow":
                    self.server.slow_received.touch()
                    time.sleep(0.3)
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body) + delta))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # Explicit disconnect while the slow request was in flight.


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.slow_received = Path(directory, "slow-request-received")
        server.playlists = server.catalogs = 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run([sys.argv[1], str(server.server_port), str(server.slow_received)], check=True, timeout=15)
            assert server.playlists == 5 and server.catalogs == 3
        finally:
            server.shutdown()
