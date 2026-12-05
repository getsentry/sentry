from __future__ import annotations

import hashlib
import hmac
import string
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from sentry_redis_tools.clients import RedisCluster, StrictRedis

from sentry.utils import json, redis

from .model import (
    STAGE_INDEX,
    InvalidOnboardingRun,
    OnboardingRun,
    OnboardingRunTerminal,
    ProgressUpdate,
    RunOrigin,
    RunStatus,
    apply_update,
    initial_stages,
)

compare_and_set_script = redis.load_redis_script("utils/compare_and_set.lua")
compare_and_delete_script = redis.load_redis_script("utils/compare_and_delete.lua")

RUN_LIFETIME = timedelta(days=7)
"""Maximum lifetime of a registered onboarding run."""

CLIENT_CLAIM_RETRIES = 50
"""Maximum attempts to claim a browser run when concurrent registrations race."""

CLIENT_CLAIM_RETRY_DELAY = 0.01
"""Delay between client-run claim attempts while another registration initializes."""

ATOMIC_UPDATE_RETRIES = 50
"""Maximum attempts to update a run when concurrent writers race."""

TOKEN_LENGTH = 10
"""Length of the short handoff code included in the onboarding prompt."""


class RegisteredRun(NamedTuple):
    run: OnboardingRun
    onboarding_code: str | None


class UpdatedRun(NamedTuple):
    run: OnboardingRun
    changed: bool


class ProgressUpdatedRun(NamedTuple):
    run: OnboardingRun
    changed: bool
    stage_status_changed: bool


class ClientRunClaim(NamedTuple):
    existing: OnboardingRun | None = None
    claimed_run_id: str | None = None


def get_redis_client() -> RedisCluster[bytes] | StrictRedis[bytes]:
    return redis.redis_clusters.get_binary("default")


class RunNotFound(Exception):
    pass


class RunOwnershipMismatch(Exception):
    pass


class OnboardingProgressService:
    def __init__(self) -> None:
        self.redis = get_redis_client()
        self.signing_secret = settings.SECRET_KEY.encode()

    def create_or_resume(
        self,
        *,
        user_id: int,
        organization_id: int,
        client_run_id: str,
        onboarding_code: str | None = None,
        origin: RunOrigin | None = None,
    ) -> RegisteredRun:
        index_key = self._client_index_key(user_id, organization_id, client_run_id)
        claim = self._claim_client_run(index_key)
        if claim.existing is not None:
            if onboarding_code is not None and (
                claim.existing.token_hash is None
                or not hmac.compare_digest(
                    claim.existing.token_hash, self._hash_token(onboarding_code)
                )
            ):
                raise RunOwnershipMismatch
            return RegisteredRun(claim.existing, onboarding_code)

        assert claim.claimed_run_id is not None
        now = datetime.now(timezone.utc)
        ttl = int(RUN_LIFETIME.total_seconds())
        token_hash = self._hash_token(onboarding_code) if onboarding_code is not None else None
        token_key = self._token_index_key(token_hash) if token_hash is not None else None
        try:
            if token_key is not None:
                self._claim_token_index(token_key, claim.claimed_run_id, ttl)
            run = OnboardingRun(
                origin=origin,
                run_id=claim.claimed_run_id,
                channel_id=uuid.uuid4().hex,
                token_hash=token_hash,
                client_run_id=client_run_id,
                user_id=user_id,
                organization_id=organization_id,
                created_at=now,
                updated_at=now,
                expires_at=now + RUN_LIFETIME,
                sequence=0,
                stages=initial_stages(),
            )
            self.redis.set(self._state_key(claim.claimed_run_id), self._serialize(run), ex=ttl)
        except Exception:
            if token_key is not None:
                self._release_index(token_key, claim.claimed_run_id)
            self._release_index(index_key, claim.claimed_run_id)
            raise

        return RegisteredRun(run, onboarding_code)

    def get(self, *, run_id: str, user_id: int, organization_id: int) -> OnboardingRun | None:
        run = self._load(self._state_key(run_id))
        if run is None or datetime.now(timezone.utc) >= run.expires_at:
            return None
        if run.user_id != user_id or run.organization_id != organization_id:
            return None
        return run

    @sensitive_variables()
    def issue_reporting_code(self, *, run_id: str, user_id: int, organization_id: int) -> str:
        run = self.get(run_id=run_id, user_id=user_id, organization_id=organization_id)
        if run is None:
            raise RunNotFound

        # A domain-separated derivation lets retries recover the code without
        # persisting it in plaintext. Match the existing ten-character alphabet.
        digest = hmac.new(
            self.signing_secret,
            f"agentic-onboarding:reporting-code:{run_id}".encode(),
            hashlib.sha256,
        ).digest()
        value = int.from_bytes(digest)
        alphabet = string.ascii_letters + string.digits
        characters = []
        for _ in range(TOKEN_LENGTH):
            value, index = divmod(value, len(alphabet))
            characters.append(alphabet[index])
        code = "".join(characters)
        token_hash = self._hash_token(code)

        def activate(current: OnboardingRun) -> OnboardingRun:
            if current.user_id != user_id or current.organization_id != organization_id:
                raise RunNotFound
            if datetime.now(timezone.utc) >= current.expires_at:
                raise RunNotFound
            if current.run_status is not RunStatus.ACTIVE:
                raise OnboardingRunTerminal("Onboarding run is terminal")
            if current.token_hash is not None and current.token_hash != token_hash:
                raise ValueError("Onboarding run already has a reporting code")
            return replace(current, token_hash=token_hash)

        activate(run)
        self._claim_token_index(self._token_index_key(token_hash), run_id, self._remaining_ttl(run))
        self._atomic_update(run_id, activate)
        return code

    def get_active_by_token(
        self, *, token: str, user_id: int, organization_id: int
    ) -> OnboardingRun | None:
        """Return the run this reporting token can still update, if any."""
        resolved = self._resolve_token(token)
        if resolved is None:
            return None
        token_hash, run_id = resolved
        run = self.get(run_id=run_id, user_id=user_id, organization_id=organization_id)
        if run is None or run.token_hash != token_hash:
            return None
        return run if run.run_status is RunStatus.ACTIVE else None

    def update(
        self,
        *,
        token: str,
        user_id: int,
        organization_id: int,
        update: ProgressUpdate[Any],
    ) -> ProgressUpdatedRun:
        resolved = self._resolve_token(token)
        if resolved is None:
            raise RunNotFound
        token_hash, run_id = resolved

        stage_status_changed = False

        def mutate(run: OnboardingRun) -> OnboardingRun:
            nonlocal stage_status_changed
            if run.token_hash != token_hash:
                raise RunNotFound
            if run.user_id != user_id or run.organization_id != organization_id:
                raise RunOwnershipMismatch
            stage_index = STAGE_INDEX[update.stage]
            previous_status = run.stages[stage_index].status
            updated = apply_update(run, update, datetime.now(timezone.utc))
            stage_status_changed = previous_status is not updated.stages[stage_index].status
            return updated

        run, changed = self._atomic_update(run_id, mutate)
        return ProgressUpdatedRun(run, changed, stage_status_changed)

    def cancel(self, *, run_id: str, user_id: int, organization_id: int) -> OnboardingRun:
        def mutate(run: OnboardingRun) -> OnboardingRun:
            if run.user_id != user_id or run.organization_id != organization_id:
                raise RunNotFound
            if run.run_status is RunStatus.CANCELLED:
                return run
            if run.run_status is not RunStatus.ACTIVE:
                raise OnboardingRunTerminal("Onboarding run is terminal")
            now = datetime.now(timezone.utc)
            return replace(
                run,
                run_status=RunStatus.CANCELLED,
                updated_at=now,
                sequence=run.sequence + 1,
            )

        result = self._atomic_update(run_id, mutate)
        return result.run

    def _claim_client_run(self, index_key: str) -> ClientRunClaim:
        """Return the active indexed run or atomically claim the client id for a new run."""
        for attempt in range(CLIENT_CLAIM_RETRIES):
            raw_indexed = self.redis.get(index_key)
            indexed_run_id = self._decode(raw_indexed)
            if indexed_run_id is not None:
                existing = self._load(self._state_key(indexed_run_id))
                if existing is None and attempt < CLIENT_CLAIM_RETRIES - 1:
                    time.sleep(CLIENT_CLAIM_RETRY_DELAY)
                    continue
                if (
                    existing is not None
                    and existing.run_status is RunStatus.ACTIVE
                    and datetime.now(timezone.utc) < existing.expires_at
                ):
                    return ClientRunClaim(existing=existing)
            claimed_run_id = uuid.uuid4().hex
            if self._compare_and_set(
                index_key, raw_indexed, claimed_run_id, int(RUN_LIFETIME.total_seconds())
            ):
                return ClientRunClaim(claimed_run_id=claimed_run_id)

        raise RuntimeError("Unable to claim an onboarding client run")

    def _claim_token_index(self, key: str, run_id: str, ttl: int) -> None:
        for attempt in range(CLIENT_CLAIM_RETRIES):
            raw_indexed = self.redis.get(key)
            indexed_run_id = self._decode(raw_indexed)
            if indexed_run_id == run_id:
                return
            if indexed_run_id is not None:
                existing = self._load(self._state_key(indexed_run_id))
                if existing is None and attempt < CLIENT_CLAIM_RETRIES - 1:
                    time.sleep(CLIENT_CLAIM_RETRY_DELAY)
                    continue
                if (
                    existing is not None
                    and existing.run_status is RunStatus.ACTIVE
                    and datetime.now(timezone.utc) < existing.expires_at
                ):
                    raise ValueError("Onboarding code is already in use")

            if self._compare_and_set(key, raw_indexed, run_id, ttl):
                return

        raise RuntimeError("Unable to claim onboarding code")

    def _release_index(self, key: str, run_id: str) -> None:
        compare_and_delete_script((key,), (run_id,), self.redis)

    def _atomic_update(
        self, run_id: str, mutate: Callable[[OnboardingRun], OnboardingRun]
    ) -> UpdatedRun:
        key = self._state_key(run_id)
        for _ in range(ATOMIC_UPDATE_RETRIES):
            raw = self.redis.get(key)
            if raw is None:
                raise RunNotFound
            current = self._deserialize(raw)
            updated = mutate(current)
            if updated == current:
                return UpdatedRun(current, False)

            if self._compare_and_set(
                key, raw, self._serialize(updated), self._remaining_ttl(updated)
            ):
                return UpdatedRun(updated, True)

        raise RuntimeError("Unable to update onboarding progress")

    def _compare_and_set(
        self, key: str, expected: bytes | str | None, value: str, ttl: int
    ) -> bool:
        """
        Set key only if it still holds expected
        """
        result = compare_and_set_script(
            (key,),
            ("1" if expected is not None else "0", expected or b"", value, ttl),
            self.redis,
        )
        return bool(result)

    def _remaining_ttl(self, run: OnboardingRun) -> int:
        remaining = run.expires_at - datetime.now(timezone.utc)
        if remaining.total_seconds() <= 0:
            raise RunNotFound
        return max(1, int(remaining.total_seconds()))

    def _resolve_token(self, token: str) -> tuple[str, str] | None:
        """Return the token's hash and the ID of the run it reports to."""
        if len(token) != TOKEN_LENGTH or not token.isalnum():
            return None
        token_hash = self._hash_token(token)
        run_id = self._decode(self.redis.get(self._token_index_key(token_hash)))
        return (token_hash, run_id) if run_id is not None else None

    def _hash_token(self, token: str) -> str:
        # The handoff code is intentionally short enough to paste into a prompt, which
        # also makes it practical to enumerate. A keyed digest avoids storing the raw
        # code and prevents a Redis snapshot alone from validating offline guesses.
        return hmac.new(self.signing_secret, token.encode(), hashlib.sha256).hexdigest()

    def _load(self, key: str) -> OnboardingRun | None:
        raw = self.redis.get(key)
        if raw is None:
            return None

        try:
            return self._deserialize(raw)
        except RunNotFound:
            return None

    @staticmethod
    def _state_key(run_id: str) -> str:
        return f"agentic-onboarding:run:{{{run_id}}}:state"

    @staticmethod
    def _token_index_key(token_hash: str) -> str:
        return f"agentic-onboarding:token:{token_hash}"

    @staticmethod
    def _client_index_key(user_id: int, organization_id: int, client_run_id: str) -> str:
        digest = hashlib.sha256(client_run_id.encode()).hexdigest()
        return f"agentic-onboarding:client:{organization_id}:{user_id}:{digest}"

    @staticmethod
    def _serialize(run: OnboardingRun) -> str:
        return json.dumps(run.to_dict())

    @staticmethod
    def _deserialize(raw: bytes | str) -> OnboardingRun:
        try:
            return OnboardingRun.from_dict(json.loads(raw))
        except (json.JSONDecodeError, InvalidOnboardingRun, TypeError) as error:
            raise RunNotFound from error

    @staticmethod
    def _decode(value: bytes | str | None) -> str | None:
        return value.decode() if isinstance(value, bytes) else value


def get_onboarding_progress_service() -> OnboardingProgressService:
    return OnboardingProgressService()
