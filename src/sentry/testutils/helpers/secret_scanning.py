import base64
import hashlib

import meteorjson as orjson
import responses
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


class PartnerKey:
    """A partner signing key, with the key list entry that publishes it."""

    def __init__(self) -> None:
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        public_key = self.private_key.public_key()
        spki = public_key.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.key_id = hashlib.sha256(spki).hexdigest()
        self.pem = public_key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode()

    def sign(self, payload: bytes) -> str:
        signature = self.private_key.sign(payload, ec.ECDSA(hashes.SHA256()))
        return base64.b64encode(signature).decode()

    def entry(self, key_id: str | None = None) -> dict[str, object]:
        return {"key_identifier": key_id or self.key_id, "key": self.pem, "is_current": True}


def publish_keys(keys_url: str, *entries: dict[str, object]) -> None:
    responses.add(
        responses.GET,
        keys_url,
        body=orjson.dumps({"public_keys": list(entries)}),
        content_type="application/json",
    )
