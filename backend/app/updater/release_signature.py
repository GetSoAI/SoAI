"""SoAI - Versioned release manifest verification [backend/app/updater/release_signature.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import base64
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA87PublicKey

from app.updater.release_contract import ReleaseSigningPolicy
from core.errors.exceptions import ValidationError
from core.filesystem.open_files import open_binary

__all__ = (
    "MAX_RELEASE_SIGNATURE_BYTES",
    "release_public_key_fingerprint",
    "verify_release_manifest_signature",
)

MAX_RELEASE_SIGNATURE_BYTES = 8192


def _decode_base64_exact(raw_bytes: bytes, *, expected_size: int, label: str) -> bytes:
    try:
        decoded = base64.b64decode(raw_bytes.strip(), validate=True)
    except ValueError as exception:
        raise ValidationError(f"{label} is not valid Base64.") from exception
    if len(decoded) != expected_size:
        raise ValidationError(f"{label} has an invalid length.")
    return decoded


def _read_release_public_key(public_key_path: str, policy: ReleaseSigningPolicy) -> bytes:
    try:
        with open_binary(public_key_path, mode="rb") as file_handle:
            encoded = file_handle.read(4097)
            if len(encoded) > 4096:
                raise ValidationError("Release public key exceeds its size limit.")
            return _decode_base64_exact(
                encoded,
                expected_size=policy.public_key_bytes,
                label="Release public key",
            )
    except OSError as exception:
        raise ValidationError("Release public key is missing or unreadable.") from exception


def release_public_key_fingerprint(
    public_key_path: str, policy: ReleaseSigningPolicy = ReleaseSigningPolicy.ED25519
) -> str:
    return hashlib.sha256(_read_release_public_key(public_key_path, policy)).hexdigest()


def verify_release_manifest_signature(
    *,
    manifest_bytes: bytes,
    signature_bytes: bytes,
    public_key_path: str,
    policy: ReleaseSigningPolicy = ReleaseSigningPolicy.ED25519,
) -> str:
    try:
        public_key_bytes = _read_release_public_key(public_key_path, policy)
        signature = _decode_base64_exact(
            signature_bytes,
            expected_size=policy.signature_bytes,
            label="Release manifest signature",
        )
        if policy == ReleaseSigningPolicy.MLDSA87:
            MLDSA87PublicKey.from_public_bytes(public_key_bytes).verify(signature, manifest_bytes)
        elif policy == ReleaseSigningPolicy.ED25519:
            Ed25519PublicKey.from_public_bytes(public_key_bytes).verify(signature, manifest_bytes)
        else:
            raise ValidationError("Unsupported release signing policy.")
        return hashlib.sha256(public_key_bytes).hexdigest()
    except InvalidSignature as exception:
        raise ValidationError("Release manifest signature verification failed.") from exception
