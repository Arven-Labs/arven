import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from apps.entitlements.keys import get_issuer

KID = "k-teste"
ISS = "https://conta.example"
AUD = "arca-backup-teste"


@pytest.fixture
def signing_key(tmp_path, monkeypatch):
    """Uma chave nova por teste, num arquivo como o de produção. Nunca é commitada."""
    key = Ed25519PrivateKey.generate()
    path = tmp_path / "signing.pem"
    path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    path.chmod(0o600)
    monkeypatch.setenv("ARVEN_PORTAL_SIGNING_KEY_FILE", str(path))
    monkeypatch.setenv("ARVEN_PORTAL_KID", KID)
    monkeypatch.setenv("ARVEN_PORTAL_ISS", ISS)
    monkeypatch.setenv("ARVEN_PORTAL_AUD", AUD)
    get_issuer.cache_clear()
    yield key
    get_issuer.cache_clear()
