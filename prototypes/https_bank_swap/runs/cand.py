# flake8: noqa
# PROTOTYPE (issue #93): as run on 2026-12-17; kept as a record, not maintained.
import sys, time

sys.path.insert(0, "prototypes/https_bank_swap")
import bench

S = sys.argv[1]
b = bench.Board()
print("start", b.ask("PROT:BANK?"))
b.set_time()
r = b.download("https://ntp.gte.test:8443/cand.bin")
print(
    "download",
    r["state"],
    r["error"],
    r["got"],
    r["total_ms"],
    "ms",
    r["sha256"],
    "heap_low",
    r["heap_low"],
)
print("spare", b.ask("PROT:BANK?"))
n = len(open(S + "/uart.log", "rb").read())
b.say("PROT:BANK:SWAP")
time.sleep(2)
b = bench.Board()
print(repr(b.ask("*IDN?")), repr(b.ask("SYST:ERR?")))
for _ in range(5):
    time.sleep(15)
    print("up", b.ask('SYST:GTE:CORE:STAT? "uptime"'), b.ask("SYST:ERR?"))
print(repr(b.ask("*IDN?")))
log = open(S + "/uart.log", "rb").read()[n:].decode(errors="replace")
print("boots", log.count("GTE boot env"), "FATAL", log.count("FATAL"))
print(
    "\n".join(
        l
        for l in log.splitlines()
        if "boot env" in l
        or "reset reason" in l
        or "ERROR" in l
        or "WARN" in l
        or "Application:" in l
    )
)
