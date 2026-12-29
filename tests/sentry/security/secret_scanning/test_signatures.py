from unittest.mock import patch

import pytest
import responses
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from django.core.cache import cache

from sentry.security.secret_scanning.signatures import (
    KeysUnavailable,
    SignatureVerificationError,
    _keys_cache_key,
    verify_partner_signature,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.secret_scanning import PartnerKey, publish_keys

KEYS_URL = "https://partner.example.com/public_keys"
PAYLOAD = b'[{"id": "1"}]'


class VerifyPartnerSignatureTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.key = PartnerKey()

    def verify(self, signature: str, key_id: str, payload: bytes = PAYLOAD) -> None:
        verify_partner_signature(payload, signature, key_id, KEYS_URL)

    @responses.activate
    def test_accepts_valid_signature(self) -> None:
        publish_keys(KEYS_URL, self.key.entry())

        self.verify(self.key.sign(PAYLOAD), self.key.key_id)
        self.verify(self.key.sign(PAYLOAD), self.key.key_id.upper())

        assert len(responses.calls) == 1

    @responses.activate
    def test_rejects_signature_over_another_payload(self) -> None:
        publish_keys(KEYS_URL, self.key.entry())

        with pytest.raises(SignatureVerificationError):
            self.verify(self.key.sign(b"[]"), self.key.key_id)

    @responses.activate
    def test_rejects_malformed_signature(self) -> None:
        publish_keys(KEYS_URL, self.key.entry())

        for signature in ("not base64!", "AAAA", ""):
            with pytest.raises(SignatureVerificationError):
                self.verify(signature, self.key.key_id)

    @responses.activate
    def test_rejects_signature_from_unlisted_key(self) -> None:
        publish_keys(KEYS_URL, self.key.entry())
        other = PartnerKey()

        with pytest.raises(SignatureVerificationError):
            self.verify(other.sign(PAYLOAD), other.key_id)

    @responses.activate
    def test_ignores_key_whose_id_is_not_its_hash(self) -> None:
        other = PartnerKey()
        # Lists this key under the other key's id, next to a valid key.
        publish_keys(KEYS_URL, self.key.entry(key_id=other.key_id), PartnerKey().entry())

        with pytest.raises(SignatureVerificationError):
            self.verify(self.key.sign(PAYLOAD), other.key_id)

    @responses.activate
    def test_accepts_key_whose_id_is_not_its_hash_when_ids_are_not_checked(self) -> None:
        publish_keys(KEYS_URL, self.key.entry(key_id="key-1"))

        verify_partner_signature(
            PAYLOAD,
            self.key.sign(PAYLOAD),
            "key-1",
            KEYS_URL,
            headers={"Authorization": "Basic abc"},
            check_key_ids=False,
        )

        assert responses.calls[0].request.headers["Authorization"] == "Basic abc"

    @responses.activate
    def test_unknown_key_refetches_at_most_once_a_minute(self) -> None:
        with freeze_time("2024-03-01 12:00:00") as frozen:
            publish_keys(KEYS_URL, self.key.entry())
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)
            frozen.shift(61)

            # A fresh key list without the key: rejected.
            with pytest.raises(SignatureVerificationError):
                self.verify(self.key.sign(PAYLOAD), "0" * 64)
            # Throttled, so it can't be checked yet: retryable.
            for _ in range(3):
                with pytest.raises(KeysUnavailable):
                    self.verify(self.key.sign(PAYLOAD), "0" * 64)
            # Known keys still verify while throttled.
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)

        assert len(responses.calls) == 2

    @responses.activate
    def test_rotated_key_is_picked_up_once_the_throttle_passes(self) -> None:
        rotated = PartnerKey()
        with freeze_time("2024-03-01 12:00:00") as frozen:
            publish_keys(KEYS_URL, self.key.entry())
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)
            responses.replace(
                responses.GET,
                KEYS_URL,
                json={"public_keys": [self.key.entry(), rotated.entry()]},
            )
            frozen.shift(61)

            self.verify(rotated.sign(PAYLOAD), rotated.key_id)

        assert len(responses.calls) == 2

    @responses.activate
    def test_key_list_fetch_failure_is_retryable(self) -> None:
        responses.add(responses.GET, KEYS_URL, status=500)

        with pytest.raises(KeysUnavailable):
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)

    @responses.activate
    def test_failed_refetch_keeps_cached_keys(self) -> None:
        with freeze_time("2024-03-01 12:00:00") as frozen:
            publish_keys(KEYS_URL, self.key.entry())
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)
            responses.replace(responses.GET, KEYS_URL, status=500)
            frozen.shift(61)

            with pytest.raises(KeysUnavailable):
                self.verify(self.key.sign(PAYLOAD), "0" * 64)
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)

        assert len(responses.calls) == 2

    @responses.activate
    def test_key_list_without_usable_keys_is_retryable_and_keeps_cached_keys(self) -> None:
        other = PartnerKey()
        with freeze_time("2024-03-01 12:00:00") as frozen:
            publish_keys(KEYS_URL, self.key.entry())
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)
            for entries in ([], [other.entry(key_id=self.key.key_id)]):
                responses.replace(responses.GET, KEYS_URL, json={"public_keys": entries})
                frozen.shift(61)

                with pytest.raises(KeysUnavailable):
                    self.verify(other.sign(PAYLOAD), other.key_id)
                self.verify(self.key.sign(PAYLOAD), self.key.key_id)

        assert len(responses.calls) == 3

    @responses.activate
    def test_cold_key_list_without_usable_keys_is_retryable(self) -> None:
        publish_keys(KEYS_URL)

        with pytest.raises(KeysUnavailable):
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)

    @responses.activate
    def test_empty_cache_while_another_request_fetches_is_retryable(self) -> None:
        publish_keys(KEYS_URL, self.key.entry())
        # Another request holds the refetch lock.
        cache.add(f"{_keys_cache_key(KEYS_URL)}:refetch", True, 60)

        with pytest.raises(KeysUnavailable):
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)

        assert not responses.calls

    @responses.activate
    def test_skips_keys_the_backend_does_not_support(self) -> None:
        other = PartnerKey()
        publish_keys(KEYS_URL, other.entry(), self.key.entry())
        supported = serialization.load_pem_public_key(self.key.pem.encode())

        # The first listed key isn't supported by the backend; the second is.
        with patch(
            "sentry.security.secret_scanning.signatures.serialization.load_pem_public_key",
            side_effect=[UnsupportedAlgorithm("unsupported"), supported, supported],
        ):
            self.verify(self.key.sign(PAYLOAD), self.key.key_id)
