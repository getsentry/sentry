"""
Postgres storage parameters for a model's table, declared on the model with
`class Meta: db_table_parameters = {"vacuum_truncate": False}`.

Schema editors apply them when they create a table, the migration autodetector
emits `AlterModelTableParameters` when they change, and migrations apply them
with `ALTER TABLE ... SET/RESET`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations import state
from django.db.models import Model, options, signals
from django_zero_downtime_migrations.backends.postgres.schema import PGShareUpdateExclusive

OPTION_NAME = "db_table_parameters"
TOAST_PREFIX = "toast."

TableParameterValue = bool | int | float | str
TableParameters = Mapping[str, TableParameterValue]

_INT_MAX = 2**31 - 1


@dataclass(frozen=True)
class TableParameter:
    kind: type[bool] | type[int] | type[float] | type[str]
    # Whether Postgres also accepts the parameter as `toast.<name>`.
    toast: bool
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] = ()


# Every table and TOAST storage parameter that `ALTER TABLE ... SET` changes under
# a SHARE UPDATE EXCLUSIVE lock, which doesn't block reads or writes. Types and
# ranges follow Postgres' reloptions.c. `user_catalog_table` is left out because
# it takes an ACCESS EXCLUSIVE lock.
TABLE_PARAMETERS: dict[str, TableParameter] = {
    "fillfactor": TableParameter(int, toast=False, min=10, max=100),
    "toast_tuple_target": TableParameter(int, toast=False, min=128, max=8160),
    "parallel_workers": TableParameter(int, toast=False, min=0, max=1024),
    "autovacuum_enabled": TableParameter(bool, toast=True),
    "vacuum_truncate": TableParameter(bool, toast=True),
    "vacuum_index_cleanup": TableParameter(str, toast=True, choices=("auto", "on", "off")),
    "autovacuum_vacuum_threshold": TableParameter(int, toast=True, min=0, max=_INT_MAX),
    "autovacuum_vacuum_scale_factor": TableParameter(float, toast=True, min=0.0, max=100.0),
    # -1 disables vacuums triggered by inserts.
    "autovacuum_vacuum_insert_threshold": TableParameter(int, toast=True, min=-1, max=_INT_MAX),
    "autovacuum_vacuum_insert_scale_factor": TableParameter(float, toast=True, min=0.0, max=100.0),
    "autovacuum_analyze_threshold": TableParameter(int, toast=False, min=0, max=_INT_MAX),
    "autovacuum_analyze_scale_factor": TableParameter(float, toast=False, min=0.0, max=100.0),
    "autovacuum_vacuum_cost_delay": TableParameter(float, toast=True, min=0.0, max=100.0),
    "autovacuum_vacuum_cost_limit": TableParameter(int, toast=True, min=1, max=10000),
    "autovacuum_freeze_min_age": TableParameter(int, toast=True, min=0, max=1_000_000_000),
    "autovacuum_freeze_max_age": TableParameter(int, toast=True, min=100_000, max=2_000_000_000),
    "autovacuum_freeze_table_age": TableParameter(int, toast=True, min=0, max=2_000_000_000),
    "autovacuum_multixact_freeze_min_age": TableParameter(
        int, toast=True, min=0, max=1_000_000_000
    ),
    "autovacuum_multixact_freeze_max_age": TableParameter(
        int, toast=True, min=10_000, max=2_000_000_000
    ),
    "autovacuum_multixact_freeze_table_age": TableParameter(
        int, toast=True, min=0, max=2_000_000_000
    ),
    "log_autovacuum_min_duration": TableParameter(int, toast=True, min=-1, max=_INT_MAX),
}


def _has_kind(parameter: TableParameter, value: object) -> bool:
    # bool is a subclass of int, so it needs its own check.
    if isinstance(value, bool):
        return parameter.kind is bool
    if parameter.kind is float:
        return isinstance(value, (int, float))
    return isinstance(value, parameter.kind)


def validate_table_parameters(parameters: object) -> None:
    """
    Raise `ValueError` unless `parameters` maps supported parameter names to valid
    values. The names are written into SQL unquoted, so this check is also what
    keeps them safe to interpolate.
    """
    if not isinstance(parameters, Mapping):
        raise ValueError(f"must be a mapping, not {type(parameters).__name__}")

    for key, value in parameters.items():
        if not isinstance(key, str):
            raise ValueError(f"parameter names must be strings, not {key!r}")

        name = key.removeprefix(TOAST_PREFIX)
        parameter = TABLE_PARAMETERS.get(name)
        if parameter is None:
            raise ValueError(f"unsupported table parameter {key!r}")
        if key != name and not parameter.toast:
            raise ValueError(f"{name!r} can't be set on the TOAST table")
        if not _has_kind(parameter, value):
            raise ValueError(f"{key!r} must be of type {parameter.kind.__name__}, not {value!r}")
        if isinstance(value, str) and value not in parameter.choices:
            raise ValueError(f"{key!r} must be one of {', '.join(parameter.choices)}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if parameter.min is not None and value < parameter.min:
                raise ValueError(f"{key!r} must be at least {parameter.min}")
            if parameter.max is not None and value > parameter.max:
                raise ValueError(f"{key!r} must be at most {parameter.max}")


def get_table_parameters(model: type[Model]) -> dict[str, TableParameterValue]:
    return dict(getattr(model._meta, OPTION_NAME, None) or {})


def _render_value(value: TableParameterValue) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return f"'{value}'"
    return str(value)


def alter_table_parameters_sql(
    table: str, old: TableParameters, new: TableParameters
) -> PGShareUpdateExclusive | None:
    """
    SQL that changes the table's parameters from `old` to `new`, or None when they
    match. `table` must already be quoted.

    It resets removed parameters and then sets the full new set in sorted order,
    so the stored options come out in the same order however the table got there.
    """
    actions = []
    if removed := sorted(old.keys() - new.keys()):
        actions.append(f"RESET ({', '.join(removed)})")
    if new and new != old:
        rendered = ", ".join(f"{key} = {_render_value(new[key])}" for key in sorted(new))
        actions.append(f"SET ({rendered})")
    if not actions:
        return None
    return PGShareUpdateExclusive(
        f"ALTER TABLE {table} {', '.join(actions)}",
        use_timeouts=True,
        disable_statement_timeout=False,
    )


def alter_table_parameters(
    schema_editor: BaseDatabaseSchemaEditor,
    model: type[Model],
    old: TableParameters,
    new: TableParameters,
) -> None:
    table = schema_editor.quote_name(model._meta.db_table)
    sql = alter_table_parameters_sql(table, old, new)
    if sql is None:
        return

    # Postgres silently skips `toast.*` parameters when the table has no TOAST
    # table yet, and a TOAST table created later doesn't pick them up. Fail
    # instead, so the schema can't drift from what the model declares.
    if not schema_editor.collect_sql and any(key.startswith(TOAST_PREFIX) for key in new):
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(
                "SELECT reltoastrelid <> 0 FROM pg_class WHERE oid = %s::regclass", [table]
            )
            row = cursor.fetchone()
        if not row or not row[0]:
            raise ValueError(
                f"{model._meta.label} sets TOAST table parameters, but {table} has no TOAST table."
            )

    # The safe schema editor reads the lock's timeout flags; others run it as a string.
    schema_editor.execute(sql)  # type: ignore[arg-type]


def _validate_model_table_parameters(sender: type[Model], **kwargs: object) -> None:
    parameters = getattr(sender._meta, OPTION_NAME, None)
    if parameters is None:
        return
    try:
        validate_table_parameters(parameters)
    except ValueError as e:
        raise ImproperlyConfigured(f"{sender._meta.label}: Meta.{OPTION_NAME} {e}") from e


def _register_meta_option() -> None:
    # Django rejects unknown Meta attributes, so the option has to be registered
    # before any model that uses it is defined.
    if OPTION_NAME not in options.DEFAULT_NAMES:
        options.DEFAULT_NAMES = (*options.DEFAULT_NAMES, OPTION_NAME)
    # `ModelState.from_model` reads its own copy, bound when the module was imported.
    state.DEFAULT_NAMES = options.DEFAULT_NAMES  # type: ignore[attr-defined]


_register_meta_option()
signals.class_prepared.connect(_validate_model_table_parameters)
