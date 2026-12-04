import pytest
from django.apps.registry import Apps
from django.core.exceptions import ImproperlyConfigured
from django.db import connection, models
from django.db.migrations import state
from django.db.models import options

from sentry.db.postgres.table_parameters import (
    OPTION_NAME,
    alter_table_parameters,
    alter_table_parameters_sql,
    validate_table_parameters,
)
from sentry.testutils.pytest.fixtures import django_db_all


def test_meta_option_is_registered() -> None:
    assert OPTION_NAME in options.DEFAULT_NAMES
    assert OPTION_NAME in state.DEFAULT_NAMES  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "parameters",
    [
        {},
        {"fillfactor": 70},
        {"vacuum_truncate": False, "toast.vacuum_truncate": False},
        {"autovacuum_vacuum_scale_factor": 0.05},
        {"autovacuum_vacuum_scale_factor": 0},
        {"vacuum_index_cleanup": "off"},
        {"log_autovacuum_min_duration": -1},
    ],
)
def test_validate_accepts(parameters: dict[str, object]) -> None:
    validate_table_parameters(parameters)


@pytest.mark.parametrize(
    ("parameters", "message"),
    [
        (["vacuum_truncate"], "must be a mapping"),
        ({"user_catalog_table": True}, "unsupported table parameter 'user_catalog_table'"),
        ({"fillfactor; DROP TABLE x": 70}, "unsupported table parameter"),
        ({"toast.fillfactor": 70}, "'fillfactor' can't be set on the TOAST table"),
        ({"vacuum_truncate": "off"}, "'vacuum_truncate' must be of type bool"),
        ({"fillfactor": True}, "'fillfactor' must be of type int"),
        ({"fillfactor": 70.5}, "'fillfactor' must be of type int"),
        ({"vacuum_index_cleanup": "never"}, "must be one of auto, on, off"),
        ({"fillfactor": 5}, "'fillfactor' must be at least 10"),
        ({"autovacuum_vacuum_scale_factor": 101}, "must be at most 100.0"),
    ],
)
def test_validate_rejects(parameters: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_table_parameters(parameters)


def test_alter_sql_unchanged() -> None:
    assert alter_table_parameters_sql('"t"', {"fillfactor": 70}, {"fillfactor": 70}) is None
    assert alter_table_parameters_sql('"t"', {}, {}) is None


def test_alter_sql_sets_full_set_sorted() -> None:
    sql = alter_table_parameters_sql(
        '"t"',
        {"vacuum_truncate": False},
        {"vacuum_truncate": False, "autovacuum_vacuum_scale_factor": 0.05},
    )
    assert sql is not None
    assert str(sql) == (
        'ALTER TABLE "t" SET (autovacuum_vacuum_scale_factor = 0.05, vacuum_truncate = false)'
    )
    assert sql.use_timeouts


def test_alter_sql_resets_removed() -> None:
    sql = alter_table_parameters_sql(
        '"t"', {"fillfactor": 70, "vacuum_index_cleanup": "off"}, {"fillfactor": 70}
    )
    assert str(sql) == 'ALTER TABLE "t" RESET (vacuum_index_cleanup), SET (fillfactor = 70)'

    sql = alter_table_parameters_sql('"t"', {"fillfactor": 70, "vacuum_truncate": True}, {})
    assert str(sql) == 'ALTER TABLE "t" RESET (fillfactor, vacuum_truncate)'


def test_model_with_invalid_parameters() -> None:
    with pytest.raises(
        ImproperlyConfigured,
        match="InvalidTable: Meta.db_table_parameters 'fillfactor' can't be set on the TOAST table",
    ):

        class InvalidTable(models.Model):
            class Meta:
                apps = Apps()
                app_label = "table_parameters_test"
                db_table_parameters = {"toast.fillfactor": 70}


def _reloptions(table: str) -> tuple[list[str] | None, list[str] | None]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.reloptions, t.reloptions FROM pg_class c "
            "JOIN pg_class t ON t.oid = c.reltoastrelid WHERE c.oid = %s::regclass",
            [table],
        )
        heap, toast = cursor.fetchone()
    return heap, toast


@django_db_all
@pytest.mark.parametrize("safe", [False, True])
def test_create_model(safe: bool) -> None:
    class TableParametersTable(models.Model):
        payload = models.TextField()

        class Meta:
            apps = Apps()
            app_label = "table_parameters_test"
            db_table_parameters = {"fillfactor": 70, "toast.vacuum_truncate": False}

    with connection.schema_editor() as schema_editor:
        setattr(schema_editor, "safe", safe)
        schema_editor.create_model(TableParametersTable)

    assert _reloptions(TableParametersTable._meta.db_table) == (
        ["fillfactor=70"],
        ["vacuum_truncate=false"],
    )


@django_db_all
def test_toast_parameters_without_toast_table() -> None:
    class NoToastTable(models.Model):
        count = models.IntegerField()

        class Meta:
            apps = Apps()
            app_label = "table_parameters_test"

    with connection.schema_editor() as schema_editor:
        schema_editor.create_model(NoToastTable)
        with pytest.raises(ValueError, match="has no TOAST table"):
            alter_table_parameters(
                schema_editor, NoToastTable, {}, {"toast.vacuum_truncate": False}
            )
