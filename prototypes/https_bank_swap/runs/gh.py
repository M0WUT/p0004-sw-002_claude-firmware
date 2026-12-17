# flake8: noqa
# PROTOTYPE (issue #93): as run on 2026-12-17; kept as a record, not maintained.
import sys, time

sys.path.insert(0, "prototypes/https_bank_swap")
import bench

U = "https://github.com/M0WUT/p0004-sw-004_gte-gps-splitter/releases/download/v0.1.0/gte-pcb-001-v1.bin"
b = bench.Board()


def go(tag, port, url=U, settime=None):
    b.say(f'PROT:VIA "10.42.0.1",{port}')
    if settime:
        b.say(f"PROT:TIME {settime}")
    else:
        b.set_time()
    r = b.download(url, 400)
    print(
        tag,
        r["state"],
        r["error"],
        r["got"],
        "total",
        r["total_ms"],
        "body",
        r["body_ms"],
        "erase",
        r["erase_ms"],
        "hs",
        r["hop0"]["handshake_ms"],
        r["hop1"]["handshake_ms"],
        "reply",
        r["hop0"]["reply_ms"],
        "low",
        r["heap_low"],
        r["sha256"][:8],
        flush=True,
    )


for i in range(3):
    go("direct", 8500)
for t in (12, 50, 150, 250):
    go(f"rtt {t}", 8500 + t)
go("clock 2040", 8500, settime=2208988800)
go("clock 2020", 8500, settime=1577836800)
go("other host", 8500, "https://example.com/x")
go("no such asset", 8500, U + "x")
go("good again", 8500)
