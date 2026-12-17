# PROTOTYPE: HTTPS download from GitHub, and flash bank swap (#93)

Throwaway. This branch (`prototype/https-bank-swap`) is never merged. The decisions it
supports are in [#93](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/93)
and the map, [#92](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/92).

**Question:** on LCD Board v1, can GTE download a GitHub release over HTTPS, and swap
flash banks, at a cost we can accept?

**Answer: yes.** Agreed with Dan on 2026-12-17: at least 64 KB of heap must stay free
during a download (108 KB did), and about 2 min for a 900 KB image on a 250 ms link is
acceptable.
Measured on 2026-12-17, on the bench LCD Board (UID 44001F000751343031333736), with GTE
Core e55a7b2.

## What's here

| File | What it is |
|---|---|
| `proto_app.cc` | An Application with SCPI commands: download a URL into the spare bank, show the results, swap banks, set the clock, connect through a relay |
| `mbedtls_config_proto.h`, `psa_config_proto.h` | mbedTLS 4.1.2 (LTS) as an HTTPS client only: TLS 1.2 and 1.3, ECDHE, AES-GCM, P-256/P-384, RSA |
| `mbedtls_lib.py` | Pre-script: fetches the official mbedTLS archive, checks its SHA-256, writes a `library.json` |
| `make_roots.py` | Writes `roots.h`: 10 root CAs from this PC's store (9.5 KB), plus the bench CA with `--test-ca` |
| `make_certs.sh` | The bench CA and four server certificates: good, untrusted, wrong name, expired |
| `server.py` | The test PC as GitHub: a redirecting port and a file port for each certificate |
| `relay.py` | Lets the isolated bench link reach github.com and release-assets.githubusercontent.com only, by TLS server name. It can also simulate a longer round trip. |
| `bench.py` | Drives the board over USB SCPI |
| `runs/` | The scripts behind the results below, as run, with the session's scratch paths still in them |

Environments in `platformio.ini`: `proto-https` (image A, which trusts the bench CA),
`proto-https-b` (image B, the "second image"), `proto-https-release` (no bench CA), and
`proto-no-tls` (the same Application without TLS, for comparing sizes). One Core change:
`NetworkService::BorrowNtpSocket()` and `ReturnNtpSocket()`, so NTP waits while socket 1
is lent out.

```sh
prototypes/https_bank_swap/make_certs.sh && python3 prototypes/https_bank_swap/make_roots.py --test-ca=prototypes/https_bank_swap/bench/ca.pem
pio run -e proto-https -t upload
python prototypes/https_bank_swap/server.py 10.42.0.1 <folder of .bin files>
python prototypes/https_bank_swap/bench.py https://ntp.gte.test:8443/<file>.bin "PROT:BANK?" PROT:BANK:SWAP
```

## Results

### Size

| Build | Flash used | Static RAM |
|---|---|---|
| Core alone (`p0004-pcb-001_v1`) | 579,420 B | 195,356 B |
| Prototype without TLS | 582,980 B | 195,828 B |
| Prototype with TLS (`proto-https-release`) | 696,348 B | 197,800 B |

**TLS costs about 113 KB of flash**, including 9.5 KB of root certificates, and
about 2 KB of static RAM. The release image is 697 KB, which leaves about 200 KB under
the 900 KB limit and 327 KB under the 1 MB bank.

### Heap

Everything the download uses (the 12 KB task stack, 6 KB of buffers and all of mbedTLS)
is allocated when it starts and freed afterwards. Free heap before a download: 178,460 B.
The low-water mark was reset as each download started, so these figures are the lowest
during the download, not since boot.

| Download | Lowest free heap |
|---|---|
| Real GitHub (ECDSA P-384 chain, then an RSA 4096 chain) | 108,036 B |
| Bench server (RSA chain) | 112,600 B |
| Bench server, with 3 web clients hammering `/metrics` | 112,592 B |

So a download takes **about 70 KB at its peak**, of which roughly 50 KB is mbedTLS, and
**at least 108 KB stayed free**. The
download task's 12 KB stack never had more than 3.9 KB in use. Home Assistant was off
on this board's config, so its connection's memory isn't included.

### Time

The real GitHub, through `relay.py`, with the board downloading the 580,788-byte v0.1.0
GPS Splitter pre-release:

| Board to GitHub round trip | Total | Of which TLS handshakes |
|---|---|---|
| ~12 ms (this PC's real round trip, relay with no added delay) | 7.6 s | 0.31 + 0.15 s |
| 12 ms, one 2 KB window per round trip | 9.4 s | 0.32 + 0.16 s |
| 50 ms | 20.0 s | 0.33 + 0.22 s |
| 150 ms | 47.9 s | 0.43 + 0.41 s |
| 250 ms | 76.6 s | 0.53 + 0.61 s |

Erasing the spare bank's sectors as the download reaches them takes about 4.4 s of each
total (0.9 s per 128 KB sector). Programming takes 1.5 s. Erasing and programming happen
while the network is quiet, and the remote end simply waits.

**The W5500's 2 KB receive window per socket limits the speed:** one window per round
trip. Through the relay, the board's TCP ends at this PC, so the relay holds each 2 KB
until the board has acknowledged it, plus the round trip. This models the bulk
transfer fairly. It is optimistic about the start, though: the board's own sends and its
TCP connect aren't delayed, so each hop's handshake is missing a few round trips (under
2 s in all at 250 ms), and there's no packet loss. Scaled up, a 900 KB image at 250 ms
would take about 2 min, right at the limit. If that matters, the W5500 can give socket
1 a bigger share of its 16 KB of buffers.

**DNS:** through the relay, the board connected to the relay's address, so it never
looked up github.com or release-assets.githubusercontent.com. Lookups on socket 1 were
tested only against the bench DNS (ntp.gte.test, 2–4 ms). The release-assets name may
answer with a CNAME first. `ParseDnsReply` skips CNAMEs, but only on paper: no lookup
of that name has been tested.

### Certificates (all refused, as they should be)

| Case | Result |
|---|---|
| Untrusted CA (bench) | refused, `NOT_TRUSTED` |
| Wrong host name (bench) | refused, `CN_MISMATCH` |
| Expired (bench) | refused, `EXPIRED` |
| Clock set to 2037 (real GitHub) | refused, `EXPIRED` |
| Clock set to 2020 (real GitHub) | refused, `FUTURE` |
| A host the relay doesn't allow | the connection is dropped |
| An asset that doesn't exist (real GitHub) | refused: neither a 200 nor a redirect |

TLS 1.3 and TLS 1.2 both work. GitHub's redirect has a 3.8 KB header and a link of
about 1 KB: the client keeps only `Location` and `Content-Length`, in a 2 KB line buffer.

### Bank swap

| Check | Result |
|---|---|
| Write a second image to the spare bank while running | yes, from both banks |
| Swap and start it (option bytes programmed, then a restart) | yes. 3–312 ms to program, back on USB in ~5 s |
| Swap back | yes, from both sides |
| The downloaded GitHub release runs after the swap | yes, `*IDN?` gave the GPS Splitter v0.1.0, and it stayed up 60–75 s with one boot and no errors |
| OpenOCD `program` (as conftest does), with either bank active | yes, it writes the running bank |
| `pio run -t upload`, with the banks swapped | yes |
| `pio debug`: breakpoint, backtrace and step, either bank active | yes |
| OpenOCD writing the spare bank | yes, with `-c "set DUAL_BANK 1"` before the target config. Otherwise OpenOCD only knows the bank at 0x08000000. |
| Recovering over the STLINK from an image that can't swap back | yes. `stm32h7x option_write 0 0x20 <0 or 0x80000000> 0x80000000` and a reset run the other bank again, with no reflash |

## Notes for the build tickets

- `MBEDTLS_PSA_ASSUME_EXCLUSIVE_BUFFERS` is needed. Without it, PSA copies every input to
  the heap first, so hashing the image in flash asked for 700 KB, and that was a Fatal
  Error.
- p256-m can't be used: mbedTLS refuses a TLS build where only some curves have a
  driver, and GitHub's chain needs P-384.
- After changing the mbedTLS config, delete `.pio/build/<env>/lib*/mbedtls*`. The
  config header is included through a macro, which PlatformIO can't follow.
- In the HAL, `FLASH_BANK_2` and 0x08100000 always mean the spare bank, whichever bank
  is running. Invalidate the D-cache before reading back what was written.
- Right after `TcpConnect()`, the W5500 reads as INIT for a moment, which
  `GetTcpState()` reports as kClosed. Give it ~50 ms before reading that as refused.
- Adding an environment to `platformio.ini` makes PlatformIO delete every build folder.
- mbedTLS 3.6 LTS ends in early 2027, so this uses 4.1 LTS.
