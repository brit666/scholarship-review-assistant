"""AES-256-GCM envelope encryption and Ed25519 decision signing (CLAUDE.md section 12).

Library primitives only (NIST SP 800-38D nonce rules: fresh random 96-bit nonce per encryption; RFC 8032).
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from typing import Any

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION = b"\x01"
_NONCE = 12
_WRAPPED = 32 + 16  # data key + GCM tag


class DecryptionError(Exception):
    pass


def make_aad(tenant_id: str, resource_type: str, resource_id: str) -> bytes:
    """Associated data binding a ciphertext to its tenant and record."""
    return f"{tenant_id}|{resource_type}|{resource_id}".encode()


def encrypt_blob(master_key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    """Envelope: random per-record data key, wrapped by the master key. Layout:
    version(1) | wrap_nonce(12) | wrapped_key(48) | nonce(12) | ciphertext+tag."""
    data_key = AESGCM.generate_key(bit_length=256)
    wrap_nonce, nonce = os.urandom(_NONCE), os.urandom(_NONCE)
    wrapped = AESGCM(master_key).encrypt(wrap_nonce, data_key, aad)
    return _VERSION + wrap_nonce + wrapped + nonce + AESGCM(data_key).encrypt(nonce, plaintext, aad)


def decrypt_blob(master_key: bytes, blob: bytes, aad: bytes) -> bytes:
    try:
        if blob[:1] != _VERSION:
            raise DecryptionError("unknown ciphertext version")
        wrap_nonce = blob[1 : 1 + _NONCE]
        wrapped = blob[1 + _NONCE : 1 + _NONCE + _WRAPPED]
        nonce = blob[1 + _NONCE + _WRAPPED : 1 + 2 * _NONCE + _WRAPPED]
        body = blob[1 + 2 * _NONCE + _WRAPPED :]
        data_key = AESGCM(master_key).decrypt(wrap_nonce, wrapped, aad)
        return AESGCM(data_key).decrypt(nonce, body, aad)
    except InvalidTag:
        raise DecryptionError("ciphertext failed authentication") from None


def encrypt_json(master_key: bytes, value: Any, aad: bytes) -> bytes:
    return encrypt_blob(master_key, canonical_json(value), aad)


def decrypt_json(master_key: bytes, blob: bytes, aad: bytes) -> Any:
    return json.loads(decrypt_blob(master_key, bytes(blob), aad))


# ----- signing -----


def canonical_json(value: Any) -> bytes:
    """Sorted keys, UTF-8, no whitespace."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def key_id(public_key: Ed25519PublicKey) -> str:
    raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return sha256_hex(raw)[:16]


def build_payload(
    *,
    resource_type: str,
    resource_id: str,
    approved_version: int,
    decision: str,
    reason: str,
    rule_version: str,
    signer_id: str,
    timestamp: datetime,
) -> dict[str, Any]:
    return {
        "resource_type": resource_type,
        "resource_id": str(resource_id),
        "approved_version": approved_version,
        "decision": decision,
        "reason_hash": sha256_hex(reason.encode("utf-8")),
        "rule_version": rule_version,
        "signer_id": str(signer_id),
        "timestamp": timestamp.astimezone(UTC).isoformat(),
    }


def sign_payload(private_key: Ed25519PrivateKey, payload: dict[str, Any]) -> tuple[bytes, str]:
    data = canonical_json(payload)
    return private_key.sign(data), sha256_hex(data)


def verify_decision(
    public_key: Ed25519PublicKey, payload: dict[str, Any], signature: bytes, signed_payload_hash: str
) -> bool:
    """Deterministic verification: the payload must hash to the stored hash AND the signature must verify."""
    data = canonical_json(payload)
    if sha256_hex(data) != signed_payload_hash:
        return False
    try:
        public_key.verify(bytes(signature), data)
    except InvalidSignature:
        return False
    return True
