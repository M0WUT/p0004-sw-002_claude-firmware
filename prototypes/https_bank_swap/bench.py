"""PROTOTYPE (issue #93): talks to the board for the measurements. Import it, or:

    python bench.py "PROT:BANK?" https://...   (a URL downloads, and waits)
"""

import glob
import json
import os
import subprocess
import sys
import time

import serial

OOCD = os.path.expanduser("~/.platformio/packages/tool-openocd")


def openocd(commands, timeout=180, dual=False):
    r = subprocess.run(
        [f"{OOCD}/bin/openocd", "-s", f"{OOCD}/openocd/scripts"]
        + ["-f", "interface/stlink.cfg"]
        + ["-c", f"adapter serial {os.environ['GTE_STLINK']}"]
        + (["-c", "set DUAL_BANK 1"] if dual else [])
        + ["-f", "target/stm32h7x.cfg", "-c", commands],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return r.stdout + r.stderr


class Board:
    def __init__(self, timeout=40):
        end = time.time() + timeout
        while True:
            try:
                path = glob.glob("/dev/serial/by-id/usb-M0WUT_GTE*")[0]
                self.port = serial.Serial(path, 115200, timeout=3)
                self.port.reset_input_buffer()
                if self.ask("*IDN?"):
                    return
            except (IndexError, OSError):
                pass
            if time.time() > end:
                raise SystemExit("no board on USB")
            time.sleep(0.3)

    def say(self, line):
        self.port.write((line + "\n").encode())

    def ask(self, line):
        self.say(line)
        return self.port.readline().decode().strip()

    def json(self, line):
        return json.loads(self.ask(line))

    def set_time(self):
        self.say(f"PROT:TIME {int(time.time())}")

    def download(self, url, limit=180):
        self.say(f'PROT:DOWN "{url}"')
        end = time.time() + limit
        while time.time() < end:
            time.sleep(0.5)
            r = self.json("PROT:STAT?")
            if not r["running"]:
                return r
        raise SystemExit(f"still running: {r}")


if __name__ == "__main__":
    b = Board()
    for a in sys.argv[1:]:
        if a.startswith("https://"):
            b.set_time()
            print(json.dumps(b.download(a), indent=1))
        elif "?" in a:
            print(b.ask(a))
        else:
            b.say(a)
            print(b.ask("SYST:ERR?"))
