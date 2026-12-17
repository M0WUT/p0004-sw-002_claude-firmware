# flake8: noqa
# PROTOTYPE (issue #93): as run on 2026-12-17; kept as a record, not maintained.
# Heap low-water under load: SCPI over USB and TCP, 3 web clients, while downloading
import sys, time, threading, socket, urllib.request

sys.path.insert(0, "prototypes/https_bank_swap")
import bench

b = bench.Board()
ip = "10.42.0.9"
b.set_time()
stop = [0]
n = [0, 0]


def web():
    while not stop[0]:
        try:
            urllib.request.urlopen(f"http://{ip}/metrics", timeout=5).read()
            n[0] += 1
        except Exception:
            n[1] += 1


ts = [threading.Thread(target=web) for _ in range(3)]
[t.start() for t in ts]
out = []
for i in range(3):
    r = b.download("https://ntp.gte.test:8443/cand.bin")
    out.append(r)
    print(
        r["state"],
        r["error"],
        r["total_ms"],
        "ms low",
        r["heap_low"],
        "before",
        r["heap_before"],
        "hs",
        r["hop0"]["handshake_ms"],
        r["hop1"]["handshake_ms"],
        "stack_free",
        r["stack_free"],
        "ok/err",
        n,
        flush=True,
    )
stop[0] = 1
[t.join() for t in ts]
r = b.download("https://ntp.gte.test:8443/cand.bin")
print("quiet", r["total_ms"], r["heap_low"], r["heap_now"], r["stack_free"])
print(b.ask("SYST:ERR?"))
