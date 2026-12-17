"""PROTOTYPE (issue #93): writes roots.h, the built-in certificate authorities, from
this PC's CA store, and the bench test CA's with --test-ca=ca.pem."""

import base64
import re
import sys
from pathlib import Path

ROOTS = [
    "Sectigo_Public_Server_Authentication_Root_E46",  # github.com today
    "ISRG_Root_X1",  # release-assets.githubusercontent.com today
    "ISRG_Root_X2",
    "Sectigo_Public_Server_Authentication_Root_R46",
    "USERTrust_ECC_Certification_Authority",
    "USERTrust_RSA_Certification_Authority",
    "DigiCert_Global_Root_G2",
    "DigiCert_Global_Root_G3",
    "GTS_Root_R1",
    "GTS_Root_R4",
]


def der(path: Path) -> bytes:
    m = re.search(r"-----BEGIN CERTIFICATE-----(.*?)-----END", path.read_text(), re.S)
    assert m, path
    return base64.b64decode(m.group(1))


def array(name: str, data: bytes) -> str:
    rows = [data[i : i + 16] for i in range(0, len(data), 16)]  # noqa: E203
    body = "\n".join("    " + " ".join(f"0x{b:02X}," for b in r) for r in rows)
    return f"constexpr uint8_t {name}[] = {{\n{body}}};\n"


def constant(root: str) -> str:
    """Google style: kSectigoPublicServerAuthenticationRootE46."""
    return "k" + "".join(w[:1].upper() + w[1:] for w in root.split("_"))


out = ["#pragma once", "#include <cstddef>", "#include <cstdint>", ""]
for r in ROOTS:
    out.append(array(constant(r), der(Path(f"/etc/ssl/certs/{r}.pem"))))
names = [constant(r) for r in ROOTS]
table = "\n".join(f"    {{{n}, sizeof({n})}}," for n in names)
out.append("struct Root {\n  const uint8_t *der;\n  size_t size;\n};")
out.append(f"constexpr Root kRoots[] = {{\n{table}\n}};\n")
here = Path(__file__).parent
(here / "roots.h").write_text("\n".join(out))
for a in sys.argv[1:]:
    if a.startswith("--test-ca="):
        text = array("kTestCa", der(Path(a.split("=", 1)[1])))
        (here / "test_ca.h").write_text("#pragma once\n#include <cstdint>\n\n" + text)
print(sum(len(der(Path(f"/etc/ssl/certs/{r}.pem"))) for r in ROOTS), "bytes of roots")
