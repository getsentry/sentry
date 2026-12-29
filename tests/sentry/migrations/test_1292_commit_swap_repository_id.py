from datetime import date
import importlib

import pytest
from django.db import IntegrityError, connection
from django.db.migrations.state import StateApps

from sentry.testutils.cases import TestMigrations

migration = importlib.import_module("sentry.migrations.1292_commit_swap_repository_id")

WIDE_REPOSITORY_ID = 2_147_483_648
# Pre-squash style names, like the ones older regions carry.
LEGACY_INDEX_NAME = "sentry_commit_repository_id_5b0d2238f5b2b7e0_idx"
LEGACY_UNIQUE_NAME = "sentry_commit_repository_id_2d25b4d8949fca93_uniq"


def fetch_columns() -> dict[str, tuple[str, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_name = 'sentry_commit'
              AND column_name IN ('repository_id', 'new_repository_id')
            """
        )
        rows = cursor.fetchall()
    return {name: (data_type, nullable) for name, data_type, nullable in rows}


def fetch_index_columns(name: str) -> list[str] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT array_agg(attribute.attname ORDER BY key.position)
            FROM pg_index
            JOIN pg_class index_class ON index_class.oid = pg_index.indexrelid
            CROSS JOIN LATERAL unnest(pg_index.indkey) WITH ORDINALITY AS key(attnum, position)
            JOIN pg_attribute attribute
              ON attribute.attrelid = pg_index.indrelid
             AND attribute.attnum = key.attnum
            WHERE pg_index.indrelid = 'sentry_commit'::regclass
              AND index_class.relname = %s
            """,
            [name],
        )
        (columns,) = cursor.fetchone()
    return columns


def fetch_unique_constraint_columns(name: str) -> list[str] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT array_agg(attribute.attname ORDER BY key.position)
            FROM pg_constraint
            CROSS JOIN LATERAL unnest(pg_constraint.conkey) WITH ORDINALITY AS key(attnum, position)
            JOIN pg_attribute attribute
              ON attribute.attrelid = pg_constraint.conrelid
             AND attribute.attnum = key.attnum
            WHERE pg_constraint.conrelid = 'sentry_commit'::regclass
              AND pg_constraint.contype = 'u'
              AND pg_constraint.conname = %s
            """,
            [name],
        )
        (columns,) = cursor.fetchone()
    return columns


def fetch_check_constraints() -> dict[str, str]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT conname, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid = 'sentry_commit'::regclass AND contype = 'c'
            """
        )
        rows = cursor.fetchall()
    return dict(rows)


def fetch_catalog_snapshot() -> dict[str, list[tuple[str, ...]]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_name = 'sentry_commit'
            ORDER BY column_name
            """
        )
        columns = cursor.fetchall()

        cursor.execute(
            """
            SELECT conname, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid = 'sentry_commit'::regclass
            ORDER BY conname
            """
        )
        constraints = cursor.fetchall()

        cursor.execute(
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE tablename = 'sentry_commit'
            ORDER BY indexname
            """
        )
        indexes = cursor.fetchall()
    return {"columns": columns, "constraints": constraints, "indexes": indexes}


class SwapCommitRepositoryIdTest(TestMigrations):
    app = "sentry"
    run_until = date(2026, 12, 31)
    migrate_from = "1291_delete_target_sample_rate_project_options"
    migrate_to = "1292_commit_swap_repository_id"

    def prepare_table_shape(self) -> None:
        pass

    def setup_before_migration(self, apps: StateApps) -> None:
        self.prepare_table_shape()

        Commit = apps.get_model("sentry", "Commit")

        self.matched = Commit.objects.create(
            organization_id=self.organization.id,
            repository_id=5,
            new_repository_id=5,
            key="a" * 40,
        )
        self.mismatched = Commit.objects.create(
            organization_id=self.organization.id,
            repository_id=7,
            new_repository_id=WIDE_REPOSITORY_ID,
            key="b" * 40,
        )

    def test_wide_column_became_repository_id(self) -> None:
        with self.subTest("columns"):
            assert fetch_columns() == {
                "repository_id": ("bigint", "NO"),
                "new_repository_id": ("integer", "YES"),
            }

        with self.subTest("date_added indexes follow their columns"):
            assert fetch_index_columns(migration.REPOSITORY_ID_INDEX) == [
                "repository_id",
                "date_added",
            ]
            assert fetch_index_columns(migration.NEW_REPOSITORY_ID_INDEX) == [
                "new_repository_id",
                "date_added",
            ]
            assert fetch_index_columns(migration.TMP_INDEX) is None
            assert fetch_index_columns(LEGACY_INDEX_NAME) is None

        with self.subTest("unique constraints follow their columns"):
            assert fetch_unique_constraint_columns(migration.REPOSITORY_ID_UNIQUE) == [
                "repository_id",
                "key",
            ]
            assert fetch_unique_constraint_columns(migration.NEW_REPOSITORY_ID_UNIQUE) == [
                "new_repository_id",
                "key",
            ]
            assert fetch_unique_constraint_columns(migration.TMP_UNIQUE) is None
            assert fetch_unique_constraint_columns(LEGACY_UNIQUE_NAME) is None

        with self.subTest("check constraint follows its column"):
            checks = fetch_check_constraints()
            assert migration.REPOSITORY_ID_CHECK not in checks
            assert "new_repository_id" in checks[migration.NEW_REPOSITORY_ID_CHECK]

        with self.subTest("rows"):
            Commit = self.apps.get_model("sentry", "Commit")

            matched = Commit.objects.get(id=self.matched.id)
            assert (matched.repository_id, matched.new_repository_id) == (5, 5)

            mismatched = Commit.objects.get(id=self.mismatched.id)
            assert (mismatched.repository_id, mismatched.new_repository_id) == (
                WIDE_REPOSITORY_ID,
                7,
            )

        with self.subTest("unique constraint is enforced on the wide column"):
            with connection.cursor() as cursor:
                with pytest.raises(IntegrityError):
                    cursor.execute(
                        """
                        INSERT INTO sentry_commit
                            (organization_id, repository_id, new_repository_id, key, date_added)
                        VALUES (%s, %s, 1, %s, now())
                        """,
                        [self.organization.id, WIDE_REPOSITORY_ID, "b" * 40],
                    )

        with self.subTest("second run is a no-op"):
            snapshot_before = fetch_catalog_snapshot()
            with connection.cursor() as cursor:
                cursor.execute(migration.SWAP_SQL)
            assert fetch_catalog_snapshot() == snapshot_before


class SwapLegacyNamedCommitRepositoryIdTest(SwapCommitRepositoryIdTest):
    """The same swap when repository_id's index and unique constraint have older names."""

    def prepare_table_shape(self) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                f'ALTER INDEX "{migration.REPOSITORY_ID_INDEX}" RENAME TO "{LEGACY_INDEX_NAME}"'
            )
            cursor.execute(
                f"""
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'sentry_commit'::regclass
                  AND contype = 'u'
                  AND conname <> '{migration.NEW_REPOSITORY_ID_UNIQUE}'
                """
            )
            (current_unique,) = cursor.fetchone()
            cursor.execute(
                f'ALTER TABLE sentry_commit RENAME CONSTRAINT "{current_unique}" '
                f'TO "{LEGACY_UNIQUE_NAME}"'
            )
