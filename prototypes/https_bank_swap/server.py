"""PROTOTYPE (issue #93): the test PC as GitHub. Each certificate gets a pair of HTTPS
ports: the first redirects to the second, as github.com does, with a signed link's
worth of query string; the second serves files from a folder."""

import functools
import http.server
import ssl
import sys
import threading
from pathlib import Path

HERE = Path(__file__).parent
CERTS = {"good": 8443, "untrusted": 8453, "wrongname": 8463, "expired": 8473}


class Redirect(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        host, port = self.headers["Host"].split(":")
        self.send_response(302)
        target = f"https://{host}:{int(port) + 1}{self.path}?sig={'x' * 900}"
        self.send_header("Location", target)
        # GitHub's is this long too
        self.send_header("Content-Security-Policy", "y" * 3800)
        self.send_header("Content-Length", "0")
        self.end_headers()


def serve(address, port, handler, cert, tls12=False):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(HERE / f"bench/{cert}.pem.srv")
    if tls12:
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    s = http.server.ThreadingHTTPServer((address, port), handler)
    s.socket = ctx.wrap_socket(
        s.socket, server_side=True, do_handshake_on_connect=False  # in its own thread
    )
    threading.Thread(target=s.serve_forever, daemon=True).start()


if __name__ == "__main__":
    address, folder = sys.argv[1:]
    files = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
    for name, port in CERTS.items():
        serve(address, port, Redirect, name)
        serve(address, port + 1, files, name)
    serve(address, 8483, Redirect, "good", tls12=True)
    serve(address, 8484, files, "good", tls12=True)
    print("serving", flush=True)
    threading.Event().wait()
