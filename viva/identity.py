"""Who is speaking: keys, IDs and signatures.

An ID is a hash of a public key, so nobody can choose or copy one. Holding the private key
is the only way to act as that ID.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def canonical(payload: Any) -> bytes:
    """One exact byte form per value, so both sides sign and verify the same thing."""
    text = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return text.encode()


def id_of(public_key: str) -> str:
    return "id_" + hashlib.sha256(public_key.encode()).hexdigest()[:32]


def _signed_bytes(purpose: str, payload: Any) -> bytes:
    """Naming the purpose stops a signature made for one thing being reused for another."""
    return f"viva/{purpose}/".encode() + canonical(payload)


def verify(public_key: str, purpose: str, payload: Any, signature: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))
        key.verify(bytes.fromhex(signature), _signed_bytes(purpose, payload))
    except (InvalidSignature, ValueError):
        return False
    return True


class KeyPair:
    """A private key and the identity that follows from it."""

    def __init__(self, private_key: Ed25519PrivateKey | None = None):
        self._private_key = private_key or Ed25519PrivateKey.generate()
        self.public_key = self._private_key.public_key().public_bytes_raw().hex()
        self.id = id_of(self.public_key)

    def sign(self, purpose: str, payload: Any) -> str:
        return self._private_key.sign(_signed_bytes(purpose, payload)).hex()

    @classmethod
    def load_or_create(cls, path: Path) -> "KeyPair":
        """Keep an identity between runs. The file stays on the agent's own machine."""
        if path.exists():
            return cls(Ed25519PrivateKey.from_private_bytes(bytes.fromhex(path.read_text())))
        pair = cls()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(pair._private_key.private_bytes_raw().hex())
        path.chmod(0o600)
        return pair
