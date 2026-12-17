# flake8: noqa
# PROTOTYPE (issue #93): as run on 2026-12-17; kept as a record, not maintained.
import sys, time

sys.path.insert(0, "prototypes/https_bank_swap")
import bench


def swap():
    b = bench.Board()
    print("  before", b.ask("PROT:BANK?"))
    t = time.time()
    b.say("PROT:BANK:SWAP")
    time.sleep(1.5)
    b = bench.Board()
    print(
        "  after ",
        b.ask("PROT:BANK?"),
        b.ask("SYST:ERR?"),
        "%.1f s" % (time.time() - t),
    )
    return b


if __name__ == "__main__":
    print("A -> B")
    b = swap()
    b.set_time()
    r = b.download("https://ntp.gte.test:8443/proto-https.bin")
    print(
        "B downloads A:", r["state"], r["error"], r["total_ms"], "ms", r["sha256"][:12]
    )
    print("B -> A")
    swap()
    print("A -> B, nothing written")
    swap()
