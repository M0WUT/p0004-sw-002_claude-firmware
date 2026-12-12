# Machine setup

Everything a PC needs, beyond a fresh Ubuntu install and T3 Code, to build the firmware
and run every hardware test. Work through it once per machine. Most steps need sudo.

**Anyone who changes the machine to make something work adds the step here**, in the
section it belongs to, with the exact file or command and why it's needed. The next
machine is then set up from this page, without having to diagnose the same failures
again.

After adding yourself to a group, log out and back in. A process only gets the groups
it started with, so T3 Code and every agent session must be restarted too.

## Packages and tools

```sh
sudo apt install git gh python3-venv dnsmasq-base docker.io docker-compose-v2 \
  sigrok-cli sigrok-firmware-fx2lafw
```

- **PlatformIO**, at `~/.platformio/penv` (the tests run `~/.platformio/penv/bin/pio`):
  install it with the official installer, `get-platformio.py`.
- **Firefox** from the snap, which Ubuntu installs by default. The web page tests use
  its built-in geckodriver.
- **sigrok** (`sigrok-cli` and the fx2lafw firmware): drives the rig's USB logic
  analyser, a Saleae Logic (`0925:3881`). `sigrok-cli --scan` should list
  `fx2lafw - Saleae Logic with 8 channels`.
- **`gh auth login`**, for the issue tracker ([issue-tracker.md](issue-tracker.md)).

## Groups

```sh
sudo usermod -aG dialout,plugdev,docker "$USER"
```

- `dialout`: the serial ports (`/dev/ttyACM*`).
- `plugdev`: the STLINK-V3, the logic analyser, and the GTE's USB device port and drives (see the udev rules
  below).
- `docker`: the real Home Assistant for the Home Assistant tests.

## udev rules

`/etc/udev/rules.d/60-gte-bench.rules`: the STLINK-V3 and the GTE's USB device port
belong to `plugdev`, and ModemManager leaves them alone (it would otherwise probe the
CDC port).

```
ATTRS{idVendor}=="0483", ATTRS{idProduct}=="374f", GROUP="plugdev", MODE="0660", ENV{ID_MM_DEVICE_IGNORE}="1", ENV{ID_MM_PORT_IGNORE}="1"
ATTRS{idVendor}=="cafe", ATTRS{idProduct}=="4004", GROUP="plugdev", MODE="0660", ENV{ID_MM_DEVICE_IGNORE}="1", ENV{ID_MM_PORT_IGNORE}="1"
```

The same file gives `plugdev` the logic analyser. sigrok's own udev rule only lets an
active desktop session open it, and agents often run with nobody logged in.

```
ATTRS{idVendor}=="0925", ATTRS{idProduct}=="3881", GROUP="plugdev", MODE="0660"
```

`/etc/udev/rules.d/70-gte-storage.rules`: the GTE's two drives belong to `plugdev`, and
the desktop doesn't mount them by itself (issue #47).

```
SUBSYSTEM=="block", ATTRS{idVendor}=="cafe", ATTRS{idProduct}=="4004", GROUP="plugdev", MODE="0660", ENV{UDISKS_AUTO}="0"
```

Then `sudo udevadm control --reload && sudo udevadm trigger`.

## polkit: mounting and the bench network with no desktop session

The storage tests mount the GTE's drives with `udisksctl`. Polkit allows that without a
password only for an active local (desktop) session. Agents often run with nobody
logged in to the desktop, and every mount is then refused with "Not authorized"
(issue #53). The network tests take the bench profile down and up with `nmcli`, which
polkit refuses the same way (issue #77). `/etc/polkit-1/rules.d/50-gte-hardware-tests.rules`:

```js
// GTE hardware tests (p0004-sw-002): let dan mount and unmount drives with
// udisks, and take the bench network profiles down and up with nmcli, when
// there is no desktop session (the test runner has no seat).
polkit.addRule(function (action, subject) {
    if (subject.user == "dan" &&
        (action.id == "org.freedesktop.udisks2.filesystem-mount" ||
         action.id == "org.freedesktop.udisks2.filesystem-mount-other-seat" ||
         action.id == "org.freedesktop.udisks2.filesystem-unmount-others" ||
         action.id == "org.freedesktop.NetworkManager.network-control")) {
        return polkit.Result.YES;
    }
});
```

Replace `dan` with the user who runs the tests. Polkit picks the file up by itself. To
check, `pkcheck --action-id org.freedesktop.udisks2.filesystem-mount --process $$` and
`pkcheck --action-id org.freedesktop.NetworkManager.network-control --process $$` should
each print `polkit.result=yes`.

## The bench network, per rig

Each rig's USB Ethernet adapter is an isolated link to its LCD Board, with this PC as
the DHCP server. Never use NetworkManager's `shared` mode: it turns on forwarding. In
this example the adapter is `enx00e04cb64083`, so put in your rig's own.

- A NetworkManager profile tied to the adapter, with a static address in a subnet of its
  own and no default route:

  ```sh
  nmcli con add type ethernet con-name usb-dhcp-server ifname enx00e04cb64083 \
    ipv4.method manual ipv4.addresses 10.42.0.1/24 ipv4.never-default yes ipv6.method link-local
  ```

- A dnsmasq systemd service for that adapter only, `/etc/systemd/system/usb-dhcp.service`.
  It offers itself as DNS, resolves `ntp.gte.test` to itself, and gives 2-minute
  leases:

  ```ini
  [Unit]
  Description=DHCP server for the isolated USB Ethernet network
  After=NetworkManager.service

  [Service]
  ExecStart=/usr/sbin/dnsmasq --keep-in-foreground --conf-file=/dev/null --port=53 --no-resolv --no-hosts --address=/ntp.gte.test/10.42.0.1 --interface=enx00e04cb64083 --except-interface=lo --bind-dynamic --dhcp-authoritative --dhcp-range=10.42.0.10,10.42.0.254,255.255.255.0,2m --dhcp-option=3 --dhcp-option=6,10.42.0.1 --dhcp-leasefile=/var/lib/misc/usb-dhcp.leases --log-dhcp
  Restart=on-failure
  RestartSec=2

  [Install]
  WantedBy=multi-user.target
  ```

  Then `sudo systemctl daemon-reload && sudo systemctl enable --now usb-dhcp`.
  Install `dnsmasq-base`, not `dnsmasq`: the full package adds a system-wide
  dnsmasq service that isn't wanted.

- For Prometheus ([monitoring.md](monitoring.md)), a fixed address for the rig's LCD
  Board: add `--dhcp-host=<its MAC>,10.42.0.9` to the dnsmasq command above, then
  `sudo systemctl daemon-reload && sudo systemctl restart usb-dhcp`. 10.42.0.9 is
  outside the DHCP range and away from the network tests' static address (10.42.0.5).
  The MAC is in the lease file, `/var/lib/misc/usb-dhcp.leases`, or Network's `mac`
  Status Value. A new LCD Board needs its MAC put in.

## Docker

The real Home Assistant tests
([#53](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/53)) use the
`home_assistant_server` fixture
([hardware_tests/ha_server.py](../hardware_tests/ha_server.py)). It runs Home Assistant
and Mosquitto from [hardware_tests/ha/compose.yaml](../hardware_tests/ha/compose.yaml),
using the host's network. You need the `docker` group, the Docker service enabled
(`systemctl is-enabled docker`), and internet access the first time, to pull the
images.

The bench Prometheus and Grafana ([monitoring.md](monitoring.md)) run from
[monitoring/compose.yaml](../monitoring/compose.yaml) the same way, listening on
127.0.0.1 only (Prometheus on 9090, Grafana on 3000).

## Each clone (no sudo)

```sh
python3 -m venv hardware_tests/.venv
hardware_tests/.venv/bin/pip install -r hardware_tests/requirements.txt
git config core.hooksPath .githooks
```

A `git worktree` has no `hardware_tests/.venv`. Use the main checkout's
`hardware_tests/.venv/bin/pytest`, and set `GTE_HOOK_PYTHON` to that venv's python for
the hook.
