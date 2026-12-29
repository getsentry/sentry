from datetime import date, timedelta

import pytest

from sentry.testutils.cases import TestMigrations

RUN_UNTIL = date.today() + timedelta(days=14)


def test_migration_test_rejects_multiple_test_methods() -> None:
    with pytest.raises(TypeError, match="has 2 test methods"):

        class TwoTests(TestMigrations):
            run_until = RUN_UNTIL

            def test_one(self) -> None:
                pass

            def test_two(self) -> None:
                pass


def test_migration_test_allows_multiple_test_methods_with_override() -> None:
    class TwoTests(TestMigrations):
        run_until = RUN_UNTIL
        allow_multiple_tests = True

        def test_one(self) -> None:
            pass

        def test_two(self) -> None:
            pass


def test_migration_test_counts_inherited_test_methods() -> None:
    class Base(TestMigrations):
        run_until = RUN_UNTIL

        def test_one(self) -> None:
            pass

    with pytest.raises(TypeError, match="has 2 test methods"):

        class Child(Base):
            def test_two(self) -> None:
                pass


def test_migration_test_requires_run_until() -> None:
    with pytest.raises(TypeError, match=r"needs run_until.*run_until = date\("):

        class NoDate(TestMigrations):
            def test_one(self) -> None:
                pass


def test_migration_test_skips_after_run_until() -> None:
    class Expired(TestMigrations):
        run_until = date.today() - timedelta(days=1)

        def test_one(self) -> None:
            pass

    class Current(TestMigrations):
        run_until = date.today()

        def test_one(self) -> None:
            pass

    def skipped(cls: type[TestMigrations]) -> bool:
        return any(mark.name == "skip" for mark in getattr(cls, "pytestmark", []))

    assert skipped(Expired)
    assert not skipped(Current)
