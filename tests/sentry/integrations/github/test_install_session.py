from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import pytest
from django.utils import timezone

from sentry.integrations.github.install_session import (
    EXPIRED_INSTALL_SESSION_RETENTION,
    INSTALL_SESSION_LIFETIME,
    OUTCOME_UNKNOWN,
    InstallSession,
    InstallSessionStatus,
    InstallSessionStep,
    StateMatch,
    _get_redis_client,
    _hash_state,
    _session_key,
    _state_key,
    create_install_session,
    finish,
    get_install_session,
    issue_state,
    match_state,
    transition,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import control_silo_test
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor

RETAINED_SECONDS = int(
    (INSTALL_SESSION_LIFETIME + EXPIRED_INSTALL_SESSION_RETENTION).total_seconds()
)


@control_silo_test
class InstallSessionTest(TestCase):
    def create(self) -> InstallSession:
        return create_install_session(
            organization_id=1, creator_id=2, created_by_agent=True, github_org="octo-org"
        )

    def start_oauth(self, session: InstallSession) -> tuple[InstallSession, str]:
        issued = issue_state(
            session, to=InstallSessionStep.OAUTH, approver_id=3, browser_nonce_hash="nonce-hash"
        )
        assert issued is not None
        oauth, state = issued
        return oauth, state.get_secret_value()

    def test_create(self) -> None:
        with freeze_time("2000-01-01"):
            now = timezone.now()
            session = self.create()
            assert get_install_session(session.id) == session

        assert session.organization_id == 1
        assert session.creator_id == 2
        assert session.created_by_agent is True
        assert session.github_org == "octo-org"
        assert session.expires_at == now + INSTALL_SESSION_LIFETIME
        assert session.status is InstallSessionStatus.PENDING
        assert session.step is InstallSessionStep.CONFIRM
        ttl = _get_redis_client().ttl(_session_key(session.id))
        assert RETAINED_SECONDS - 60 < ttl <= RETAINED_SECONDS

    def test_get_rejects_unknown_and_malformed_ids(self) -> None:
        session = self.create()
        assert get_install_session("a" * 43) is None
        with patch(
            "sentry.integrations.github.install_session._get_redis_client"
        ) as get_redis_client:
            for malformed in ("", "short", f"{session.id}\n", f"{session.id}a", "{" + "a" * 42):
                assert get_install_session(malformed) is None
                assert match_state(malformed) is None
        get_redis_client.assert_not_called()

    def test_transition_records_changes(self) -> None:
        session, _ = self.start_oauth(self.create())
        linking = transition(session, to=InstallSessionStep.LINKING, github_login="octocat")
        assert linking is not None
        assert get_install_session(session.id) == linking
        assert linking.step is InstallSessionStep.LINKING
        assert linking.github_login == "octocat"
        assert linking.approver_id == 3
        assert linking.browser_nonce_hash == "nonce-hash"
        assert linking.state_hash is None
        assert linking.expires_at == session.expires_at

    def test_transition_rejects_stale_session(self) -> None:
        session = self.create()
        oauth, _ = self.start_oauth(session)
        assert transition(session, to=InstallSessionStep.OAUTH) is None
        assert issue_state(session, to=InstallSessionStep.OAUTH) is None
        assert finish(session, InstallSessionStatus.DENIED) is None
        assert get_install_session(session.id) == oauth

    def test_transition_cannot_end_session(self) -> None:
        session = self.create()
        with pytest.raises(ValueError):
            transition(session, to=InstallSessionStep.DONE)
        with pytest.raises(ValueError):
            issue_state(session, to=InstallSessionStep.DONE)

    def test_concurrent_transitions_have_one_winner(self) -> None:
        session, _ = self.start_oauth(self.create())
        barrier = Barrier(8)

        def link() -> InstallSession | None:
            barrier.wait(timeout=10)
            return transition(session, to=InstallSessionStep.LINKING)

        with ContextPropagatingThreadPoolExecutor(max_workers=8) as executor:
            results = [future.result() for future in [executor.submit(link) for _ in range(8)]]

        assert len([result for result in results if result is not None]) == 1

    def test_write_after_read_is_rejected(self) -> None:
        """The session changes between reading it and writing it back."""
        session = self.create()
        client = _get_redis_client()
        stale_value = client.get(_session_key(session.id))
        self.start_oauth(session)

        with (
            patch(
                "sentry.integrations.github.install_session._get_redis_client",
                return_value=client,
            ),
            patch.object(client, "get", return_value=stale_value),
        ):
            assert transition(session, to=InstallSessionStep.OAUTH) is None

        current = get_install_session(session.id)
        assert current is not None
        assert current.step is InstallSessionStep.OAUTH

    def test_state_is_single_use(self) -> None:
        session, state = self.start_oauth(self.create())
        assert match_state(state) == StateMatch(session_id=session.id, session=session)

        assert transition(session, to=InstallSessionStep.LINKING) is not None
        assert match_state(state) == StateMatch(session_id=session.id, session=None)

    def test_only_unknown_states_match_nothing(self) -> None:
        session, state = self.start_oauth(self.create())
        assert match_state("a" * 43) is None

        _get_redis_client().delete(_session_key(session.id))
        assert match_state(state) == StateMatch(session_id=session.id, session=None)

    def test_new_state_replaces_previous_one(self) -> None:
        session, first_state = self.start_oauth(self.create())
        issued = issue_state(session, to=InstallSessionStep.INSTALL)
        assert issued is not None
        installing, wrapped_state = issued
        second_state = wrapped_state.get_secret_value()

        assert first_state != second_state
        assert second_state not in repr(issued)
        assert match_state(first_state) == StateMatch(session_id=session.id, session=None)
        assert match_state(second_state) == StateMatch(session_id=session.id, session=installing)

    def test_finish_clears_state(self) -> None:
        session, state = self.start_oauth(self.create())
        finished = finish(session, InstallSessionStatus.COMPLETED, integration_id=7)
        assert finished is not None
        assert finished.step is InstallSessionStep.DONE
        assert finished.integration_id == 7
        assert finished.state_hash is None
        assert match_state(state) == StateMatch(session_id=session.id, session=None)

    def test_final_status_never_changes(self) -> None:
        finished = finish(self.create(), InstallSessionStatus.FAILED, detail="GitHub said no.")
        assert finished is not None
        assert finish(finished, InstallSessionStatus.COMPLETED, integration_id=7) is None
        assert transition(finished, to=InstallSessionStep.LINKING) is None
        assert issue_state(finished, to=InstallSessionStep.OAUTH) is None
        assert get_install_session(finished.id) == finished

        with freeze_time(finished.expires_at + timedelta(seconds=1)):
            assert get_install_session(finished.id) == finished

    def test_finish_requires_final_status(self) -> None:
        session = self.create()
        for status in (InstallSessionStatus.PENDING, InstallSessionStatus.EXPIRED):
            with pytest.raises(ValueError):
                finish(session, status)

    def test_changes_do_not_extend_ttl(self) -> None:
        with freeze_time("2000-01-01") as frozen:
            session = self.create()
            client = _get_redis_client()
            key = _session_key(session.id)

            frozen.shift(timedelta(minutes=5))
            oauth, _ = self.start_oauth(session)
            assert 0 < client.ttl(key) <= RETAINED_SECONDS - 5 * 60
            frozen.shift(timedelta(minutes=5))
            linking = transition(oauth, to=InstallSessionStep.LINKING)
            assert linking is not None
            assert 0 < client.ttl(key) <= RETAINED_SECONDS - 10 * 60
            frozen.shift(timedelta(minutes=5))
            assert finish(linking, InstallSessionStatus.COMPLETED, integration_id=7) is not None
            assert 0 < client.ttl(key) <= RETAINED_SECONDS - 15 * 60

    def test_nothing_is_written_once_retention_ends(self) -> None:
        with freeze_time("2000-01-01") as frozen:
            oauth, _ = self.start_oauth(self.create())
            linking = transition(oauth, to=InstallSessionStep.LINKING)
            assert linking is not None
            frozen.shift(timedelta(seconds=RETAINED_SECONDS))

            assert finish(linking, InstallSessionStatus.COMPLETED, integration_id=7) is None

    def test_state_index_is_removed_with_session(self) -> None:
        with freeze_time("2000-01-01") as frozen:
            session = self.create()
            frozen.shift(timedelta(minutes=20))
            _, state = self.start_oauth(session)

        ttl = _get_redis_client().ttl(_state_key(_hash_state(state)))
        assert 0 < ttl <= RETAINED_SECONDS - 20 * 60

    def test_expired_session(self) -> None:
        with freeze_time("2000-01-01") as frozen:
            oauth, state = self.start_oauth(self.create())
            frozen.move_to(oauth.expires_at)

            expired = get_install_session(oauth.id)
            assert expired is not None
            assert expired.status is InstallSessionStatus.EXPIRED
            assert expired.detail is None
            assert match_state(state) == StateMatch(session_id=oauth.id, session=expired)

            for session in (oauth, expired):
                assert transition(session, to=InstallSessionStep.LINKING) is None
                assert issue_state(session, to=InstallSessionStep.INSTALL) is None
                assert finish(session, InstallSessionStatus.COMPLETED, integration_id=7) is None

    def test_expired_while_linking(self) -> None:
        with freeze_time("2000-01-01") as frozen:
            oauth, _ = self.start_oauth(self.create())
            linking = transition(oauth, to=InstallSessionStep.LINKING)
            assert linking is not None
            frozen.move_to(linking.expires_at)

            expired = get_install_session(linking.id)
            assert expired is not None
            assert expired.status is InstallSessionStatus.EXPIRED
            assert expired.detail == OUTCOME_UNKNOWN
            assert transition(linking, to=InstallSessionStep.OAUTH) is None
            assert issue_state(linking, to=InstallSessionStep.OAUTH) is None

            finished = finish(linking, InstallSessionStatus.COMPLETED, integration_id=7)
            assert finished is not None
            assert finished.status is InstallSessionStatus.COMPLETED
            assert finished.detail is None
            assert get_install_session(linking.id) == finished
            assert finish(linking, InstallSessionStatus.FAILED) is None

    def test_secrets_are_not_stored_or_shown(self) -> None:
        session, state = self.start_oauth(self.create())
        stored = _get_redis_client().get(_session_key(session.id))
        assert stored is not None
        assert state not in stored
        assert session.state_hash is not None
        assert session.state_hash not in repr(session)
        assert "nonce-hash" not in repr(session)
