import base64
import binascii
import hashlib
import logging

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.cache import cache
from requests.exceptions import RequestException

from sentry.http import safe_urlopen
from sentry.utils.hashlib import sha256_text

logger = logging.getLogger(__name__)

KEYS_CACHE_SECONDS = 60 * 60
# An unknown key id refetches the key list at most this often, so requests
# signed with made-up key ids can't make us hammer the partner.
REFETCH_THROTTLE_SECONDS = 60
FETCH_TIMEOUT_SECONDS = 5


class SignatureVerificationError(Exception):
    pass


class KeysUnavailable(Exception):
    """The partner's key list couldn't be fetched, so the request should be retried."""


def verify_partner_signature(
    payload: bytes,
    signature: str,
    key_id: str,
    keys_url: str,
    *,
    headers: dict[str, str] | None = None,
    check_key_ids: bool = True,
) -> None:
    """
    Check that `signature`, a base64 DER ECDSA P-256 SHA-256 signature over
    `payload`, was made with the key that `keys_url` lists under `key_id`.
    Raises SignatureVerificationError, or KeysUnavailable when the key list
    can't be fetched.

    `headers` are sent with the key list request. With `check_key_ids`, listed
    keys whose identifier isn't the sha256 of their DER encoding are ignored.
    """
    if not payload or not signature or not key_id:
        raise SignatureVerificationError("Missing payload, signature, or key id")
    key = _public_key(keys_url, key_id.lower(), headers, check_key_ids)
    if key is None:
        raise SignatureVerificationError("Unknown key id")
    try:
        key.verify(base64.b64decode(signature, validate=True), payload, ec.ECDSA(hashes.SHA256()))
    except (binascii.Error, InvalidSignature, ValueError) as e:
        raise SignatureVerificationError("Signature does not match payload") from e


def _public_key(
    keys_url: str, key_id: str, headers: dict[str, str] | None, check_key_ids: bool
) -> ec.EllipticCurvePublicKey | None:
    cache_key = _keys_cache_key(keys_url)
    keys: dict[str, str] | None = cache.get(cache_key)
    if keys is None or key_id not in keys:
        if not cache.add(f"{cache_key}:refetch", True, REFETCH_THROTTLE_SECONDS):
            # Another request fetched the key list recently. The key may be newly
            # rotated in, so the partner should retry rather than give up.
            raise KeysUnavailable
        keys = _fetch_keys(keys_url, headers, check_key_ids)
        if keys is None:
            raise KeysUnavailable
        cache.set(cache_key, keys, KEYS_CACHE_SECONDS)
    pem = keys.get(key_id)
    if pem is None:
        return None
    key = serialization.load_pem_public_key(pem.encode())
    return key if isinstance(key, ec.EllipticCurvePublicKey) else None


def _keys_cache_key(keys_url: str) -> str:
    return "secret-scanning:partner-keys:" + sha256_text(keys_url).hexdigest()


def _fetch_keys(
    keys_url: str, headers: dict[str, str] | None, check_key_ids: bool
) -> dict[str, str] | None:
    """
    Fetch the partner's keys, keeping only P-256 keys and, with
    `check_key_ids`, only those whose identifier is the sha256 of their DER
    SubjectPublicKeyInfo. Returns None if the fetch fails or no key is usable,
    so a bad response never replaces the cached keys.
    """
    try:
        response = safe_urlopen(keys_url, headers=headers, timeout=FETCH_TIMEOUT_SECONDS)
        response.raise_for_status()
        entries = response.json().get("public_keys")
    except (RequestException, ValueError, AttributeError):
        logger.warning("secret_scanning.partner.keys-fetch-failure", extra={"url": keys_url})
        return None

    keys: dict[str, str] = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        key_id, pem = entry.get("key_identifier"), entry.get("key")
        if not isinstance(key_id, str) or not isinstance(pem, str):
            continue
        key_id = key_id.lower()
        try:
            key = serialization.load_pem_public_key(pem.encode())
        except (ValueError, UnsupportedAlgorithm):
            continue
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(
            key.curve, ec.SECP256R1
        ):
            continue
        if check_key_ids:
            spki = key.public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            if hashlib.sha256(spki).hexdigest() != key_id:
                logger.warning(
                    "secret_scanning.partner.key-id-mismatch",
                    extra={"url": keys_url, "key_id": key_id},
                )
                continue
        keys[key_id] = pem
    if not keys:
        logger.warning("secret_scanning.partner.keys-none-usable", extra={"url": keys_url})
        return None
    return keys
