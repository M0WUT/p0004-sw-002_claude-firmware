# flake8: noqa
# PROTOTYPE (issue #93): as run on 2026-12-17; kept as a record, not maintained.
# The board starts SWAPPED, running B from physical bank 2.
import sys, time, subprocess, os

sys.path.insert(0, "prototypes/https_bank_swap")
import bench

A = "/tmp/claude-1000/-home-dan-p0004-sw-002-claude-firmware/3796473c-d333-4c3c-95f7-9e22bc9431c6/scratchpad/elf/proto-https.elf"
BB = ".pio/build/proto-https-b/firmware.elf"


def state(t):
    print(f"{t}: {bench.Board().ask('PROT:BANK?')}", flush=True)


state("start")
# 1. the project's own way (conftest): program the ELF, verify, reset
o = bench.openocd(f"init; program {A} verify reset exit")
print("1 openocd program A while swapped:", "Verified OK" in o)
time.sleep(5)
state("1")
# 2. pio upload
r = subprocess.run(
    [
        os.path.expanduser("~/.platformio/penv/bin/pio"),
        "run",
        "-e",
        "proto-https-b",
        "-t",
        "upload",
    ],
    capture_output=True,
    text=True,
)
print(
    "2 pio upload B while swapped:", r.returncode, "Verified OK" in r.stdout + r.stderr
)
time.sleep(5)
state("2")
# 3. the spare bank, with DUAL_BANK
o = bench.openocd(
    "init; reset halt; program /tmp/claude-1000/-home-dan-p0004-sw-002-claude-firmware/3796473c-d333-4c3c-95f7-9e22bc9431c6/scratchpad/elf/proto-https.bin 0x08100000 verify; reset run; shutdown",
    dual=True,
)
print("3 openocd program A into the spare while swapped:", "Verified OK" in o)
if "Verified OK" not in o:
    print(o[-1500:])
time.sleep(5)
state("3")
