from datetime import timedelta

from sentry.auth.signup_verification_code import (
    MAX_SIGNUP_CODE_ATTEMPTS,
    SIGNUP_CODE_ALPHABET,
    SIGNUP_CODE_LENGTH,
    _code_key,
    _get_redis_client,
    check_signup_code,
    issue_signup_code,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test

TTL = timedelta(minutes=120)


@control_silo_test
class SignupVerificationCodeTest(TestCase):
    def test_issues_code_from_alphabet(self) -> None:
        issued = issue_signup_code("user@example.com", TTL)

        assert len(issued.code) == SIGNUP_CODE_LENGTH
        assert set(issued.code) <= set(SIGNUP_CODE_ALPHABET)
        assert issued.code not in repr(issued)

    def test_stores_only_a_hash_with_expiry(self) -> None:
        issued = issue_signup_code("User@Example.com", TTL)
        client = _get_redis_client()
        key = _code_key(issued.verification_id)

        stored = client.hgetall(key)
        assert stored["email"] == "user@example.com"
        assert issued.code not in stored["code_hash"]
        assert 0 < client.ttl(key) <= int(TTL.total_seconds())

    def test_correct_code_works_once(self) -> None:
        issued = issue_signup_code("user@example.com", TTL)

        assert check_signup_code(issued.verification_id, "user@example.com", issued.code)
        assert not check_signup_code(issued.verification_id, "user@example.com", issued.code)

    def test_accepts_lowercase_and_separators(self) -> None:
        issued = issue_signup_code("user@example.com", TTL)
        typed = f" {issued.code[:4].lower()}-{issued.code[4:].lower()} "

        assert check_signup_code(issued.verification_id, "USER@example.com", typed)

    def test_rejects_wrong_code(self) -> None:
        issued = issue_signup_code("user@example.com", TTL)
        wrong = "".join(c for c in SIGNUP_CODE_ALPHABET if c not in issued.code)[
            :SIGNUP_CODE_LENGTH
        ]

        assert not check_signup_code(issued.verification_id, "user@example.com", wrong)
        assert check_signup_code(issued.verification_id, "user@example.com", issued.code)

    def test_rejects_code_for_another_email(self) -> None:
        issued = issue_signup_code("user@example.com", TTL)

        assert not check_signup_code(issued.verification_id, "other@example.com", issued.code)

    def test_rejects_code_from_another_verification(self) -> None:
        first = issue_signup_code("user@example.com", TTL)
        second = issue_signup_code("user@example.com", TTL)

        assert not check_signup_code(second.verification_id, "user@example.com", first.code)

    def test_deletes_verification_after_too_many_attempts(self) -> None:
        issued = issue_signup_code("user@example.com", TTL)

        for _ in range(MAX_SIGNUP_CODE_ATTEMPTS):
            assert not check_signup_code(issued.verification_id, "user@example.com", "WRONG")

        assert not check_signup_code(issued.verification_id, "user@example.com", issued.code)
        assert not _get_redis_client().exists(_code_key(issued.verification_id))

    def test_unknown_verification_leaves_no_key(self) -> None:
        assert not check_signup_code("missing", "user@example.com", "ABCD2345")
        assert not _get_redis_client().exists(_code_key("missing"))
