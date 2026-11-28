import os
from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.security import crypto
from app.security.keys import ensure_keys, load_keys

KEY = os.urandom(32)
AAD = crypto.make_aad("t1", "application_evidence", "r1")


def test_round_trip_and_unicode():
    value = {"statement": "আমার পরিবারের আয় সীমিত", "gpa": 3.9}
    blob = crypto.encrypt_json(KEY, value, AAD)
    assert crypto.decrypt_json(KEY, blob, AAD) == value
    assert b"gpa" not in blob


def test_nonces_and_data_keys_are_unique():
    blobs = [crypto.encrypt_blob(KEY, b"same plaintext", AAD) for _ in range(2000)]
    assert len({b[1:13] for b in blobs}) == 2000  # wrap nonces
    assert len({b[61:73] for b in blobs}) == 2000  # data nonces
    assert len(set(blobs)) == 2000


@pytest.mark.parametrize("other_aad", [crypto.make_aad("t2", "application_evidence", "r1"),
                                       crypto.make_aad("t1", "appeal_evidence", "r1"),
                                       crypto.make_aad("t1", "application_evidence", "r2")])
def test_ciphertext_is_bound_to_tenant_type_and_record(other_aad):
    blob = crypto.encrypt_blob(KEY, b"secret", AAD)
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_blob(KEY, blob, other_aad)


def test_tampered_or_wrong_key_fails():
    blob = bytearray(crypto.encrypt_blob(KEY, b"secret", AAD))
    blob[-1] ^= 1
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_blob(KEY, bytes(blob), AAD)
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_blob(os.urandom(32), crypto.encrypt_blob(KEY, b"x", AAD), AAD)


def _signed():
    priv = Ed25519PrivateKey.generate()
    payload = crypto.build_payload(resource_type="application", resource_id="r1", approved_version=3, decision="approve",
                                   reason="because", rule_version="v1", signer_id="u1", timestamp=datetime.now(UTC))
    sig, h = crypto.sign_payload(priv, payload)
    return priv.public_key(), payload, sig, h


def test_signature_verifies():
    pub, payload, sig, h = _signed()
    assert crypto.verify_decision(pub, payload, sig, h)


@pytest.mark.parametrize("field,value", [("approved_version", 4), ("decision", "reject"), ("resource_id", "r2"),
                                         ("rule_version", "v2"), ("signer_id", "u2"), ("reason_hash", "0" * 64)])
def test_any_tampered_payload_field_fails_verification(field, value):
    pub, payload, sig, h = _signed()
    assert not crypto.verify_decision(pub, {**payload, field: value}, sig, h)


def test_tampered_signature_or_hash_fails():
    pub, payload, sig, h = _signed()
    assert not crypto.verify_decision(pub, payload, bytes([sig[0] ^ 1]) + sig[1:], h)
    assert not crypto.verify_decision(pub, payload, sig, "0" * 64)


def test_canonical_json_is_stable():
    assert crypto.canonical_json({"b": 1, "a": [1, {"d": 1, "c": 2}]}) == b'{"a":[1,{"c":2,"d":1}],"b":1}'


def test_keys_are_separate_files_and_never_overwritten(tmp_path):
    assert ensure_keys(tmp_path) is True
    first = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert {"data_encryption.key", "signing_private.pem", "signing_public.pem"} == set(first)
    assert ensure_keys(tmp_path) is False
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == first
    keys = load_keys(tmp_path)
    assert len(keys.data_key) == 32 and len(keys.signing_key_id) == 16
