#!/usr/bin/env python3
"""Vetores do token de entitlement, gerados SEM a biblioteca que o portal usa.

Monta o JSON à mão e assina com o `openssl`. O CI não roda este script.
Uso: python3 -I project/vetores/entitlement_token.py
Gera os dois literais de `portal/tests/test_issuer.py` (backup:rw e backup:ro com cota 0).

A chave, o `aud`, o `iss`, a conta, o instante e o `kid` são os de teste que o arca já publica em
`crates/arca-gateway/tests/token.rs`. Não valem para nada fora de teste.
"""

import base64
import subprocess
import tempfile
from pathlib import Path

PRIVATE_DER = (
    "302e020100300506032b657004220420"
    "cc80ae07ef9d56c87caf2235b2237c955fe0a18cfa6604693bee201d2e73aadc"
)
HEADER = '{"alg":"EdDSA","kid":"k1","typ":"arca-entitlement+jwt"}'
NOW = 1_800_000_000
PAYLOAD = (
    '{{"iss":"https://arven.example","aud":"arca-backup-staging",'
    '"sub":"0190f3a2-7c1b-7d2e-8a3f-4b5c6d7e8f90",'
    '"exp":{exp},"nbf":{now},"iat":{now},"scope":"{scope}","cota":{quota}}}'
)


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign(scope: str, quota: int, folder: Path) -> str:
    payload = PAYLOAD.format(exp=NOW + 3540, now=NOW, scope=scope, quota=quota)
    signing_input = f"{b64url(HEADER.encode())}.{b64url(payload.encode())}"
    (folder / "key.der").write_bytes(bytes.fromhex(PRIVATE_DER))
    (folder / "input").write_bytes(signing_input.encode())
    signature = subprocess.run(
        ["openssl", "pkeyutl", "-sign", "-rawin", "-keyform", "DER",
         "-inkey", str(folder / "key.der"), "-in", str(folder / "input")],
        check=True,
        capture_output=True,
    ).stdout
    return f"{signing_input}.{b64url(signature)}"


with tempfile.TemporaryDirectory() as tmp:
    for scope, quota in (("backup:rw", 10_000_000), ("backup:ro", 0)):
        print(f"{scope}: {sign(scope, quota, Path(tmp))}")
