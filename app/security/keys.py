"""Key custody (section 12): the data-encryption key and the signing key live in separate files, never in the DB."""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings
from app.security.crypto import key_id

DATA_KEY_FILE = "data_encryption.key"
SIGNING_PRIVATE_FILE = "signing_private.pem"
SIGNING_PUBLIC_FILE = "signing_public.pem"  # distribute separately from the private key


class KeysMissing(RuntimeError):
    pass


@dataclass(frozen=True)
class Keys:
    data_key: bytes
    signing_private: Ed25519PrivateKey
    signing_public: Ed25519PublicKey
    signing_key_id: str


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def ensure_keys(directory: str | Path) -> bool:
    """Create any missing key file. Never overwrites an existing key. Returns True if something was created."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    created = False
    if not (d / DATA_KEY_FILE).exists():
        _write_private(d / DATA_KEY_FILE, base64.b64encode(AESGCM.generate_key(bit_length=256)))
        created = True
    if not (d / SIGNING_PRIVATE_FILE).exists():
        private = Ed25519PrivateKey.generate()
        _write_private(
            d / SIGNING_PRIVATE_FILE,
            private.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            ),
        )
        (d / SIGNING_PUBLIC_FILE).write_bytes(
            private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        )
        created = True
    return created


def load_keys(directory: str | Path) -> Keys:
    d = Path(directory)
    try:
        data_key = base64.b64decode((d / DATA_KEY_FILE).read_bytes())
        private = serialization.load_pem_private_key((d / SIGNING_PRIVATE_FILE).read_bytes(), password=None)
    except FileNotFoundError as exc:
        raise KeysMissing(f"Key file missing in {d}: {exc.filename}. Run the init service or scripts/gen_keys.py.") from exc
    if not isinstance(private, Ed25519PrivateKey) or len(data_key) != 32:
        raise KeysMissing("Key files are malformed.")
    public = private.public_key()
    return Keys(data_key, private, public, key_id(public))


@lru_cache
def get_keys() -> Keys:
    return load_keys(get_settings().secrets_dir)
