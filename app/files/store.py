"""Private object store outside any web root. Files are AES-256-GCM encrypted with context bound to the record."""

from __future__ import annotations

import os
import secrets
import uuid
from pathlib import Path

from app.config import get_settings
from app.security.crypto import decrypt_blob, encrypt_blob, make_aad
from app.security.keys import get_keys


def _root() -> Path:
    root = Path(get_settings().object_store_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _aad(tenant_id: uuid.UUID, document_id: uuid.UUID) -> bytes:
    return make_aad(str(tenant_id), "document_file", str(document_id))


def put(tenant_id: uuid.UUID, document_id: uuid.UUID, plaintext: bytes) -> str:
    """Store encrypted; returns a server-generated random key (never derived from the client's file name)."""
    key = secrets.token_hex(24)
    blob = encrypt_blob(get_keys().data_key, plaintext, _aad(tenant_id, document_id))
    path = _root() / key
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as fh:
        fh.write(blob)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    return key


def get(tenant_id: uuid.UUID, document_id: uuid.UUID, object_key: str) -> bytes:
    if not object_key.isalnum():  # keys are hex; refuse anything path-like
        raise ValueError("bad object key")
    blob = (_root() / object_key).read_bytes()
    return decrypt_blob(get_keys().data_key, blob, _aad(tenant_id, document_id))
