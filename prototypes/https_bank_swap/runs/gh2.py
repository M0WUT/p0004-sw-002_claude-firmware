# flake8: noqa
# PROTOTYPE (issue #93): as run on 2026-12-17; kept as a record, not maintained.
import sys, time

sys.path.insert(0, "prototypes/https_bank_swap")
import bench

exec(open(sys.argv[1] + "/gh.py").read().split("for i in range")[0])
b.say("PROT:TIME 2114380800")
print(b.ask("SYST:ERR?"))
go("clock 2037", 8500, settime=2114380800)
go("good", 8500)
print(b.ask("PROT:BANK?"))
b.say("PROT:BANK:SWAP")
time.sleep(2)
b = bench.Board()
print(b.ask("*IDN?"), b.ask("SYST:ERR?"))
time.sleep(60)
print("after 60 s", b.ask("*IDN?"), b.ask("SYST:ERR?"))
