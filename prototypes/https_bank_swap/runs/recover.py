# flake8: noqa
# PROTOTYPE (issue #93): as run on 2026-12-17; kept as a record, not maintained.
import sys, time

sys.path.insert(0, "prototypes/https_bank_swap")
import bench


def opt(bit):
    o = bench.openocd(
        f"init; reset halt; stm32h7x option_read 0 0x1c; stm32h7x option_write 0 0x20 {hex(bit<<31)} 0x80000000; stm32h7x option_read 0 0x1c; reset run; shutdown"
    )
    print("\n".join(l for l in o.splitlines() if "ption" in l or "Error" in l))
    time.sleep(6)


opt(1)
b = bench.Board()
print(b.ask("*IDN?"), b.ask("PROT:BANK?"))
opt(0)
b = bench.Board()
print(b.ask("*IDN?"))
opt(1)
b = bench.Board()
print(b.ask("*IDN?"), b.ask("PROT:BANK?"))
