from tools.migrations.compare import _remove_set_compression, _remove_storage_parameters, norm

_TABLE = """\
CREATE TABLE public.sentry_pullrequest_activity_log (
    data jsonb NOT NULL,
    id bigint NOT NULL
);
"""

_COMPRESSION = (
    "ALTER TABLE ONLY public.sentry_pullrequest_activity_log "
    "ALTER COLUMN data SET COMPRESSION lz4;\n"
)


def test_remove_set_compression_strips_only_compression() -> None:
    assert _remove_set_compression(_TABLE + _COMPRESSION) == _TABLE


def test_remove_set_compression_preserves_other_alter_table() -> None:
    other = "ALTER TABLE ONLY public.sentry_other ADD CONSTRAINT x PRIMARY KEY (id);\n"
    assert _remove_set_compression(other) == other


def test_norm_ignores_compression_only_difference() -> None:
    real = f"\\connect sentry\n{_TABLE}{_COMPRESSION}"
    state = f"\\connect sentry\n{_TABLE}"
    assert norm(real) == norm(state)


_TABLE_WITH_STORAGE_PARAMETERS = """\
CREATE TABLE public.sentry_pullrequest_activity_log (
    data jsonb NOT NULL,
    id bigint NOT NULL
)
WITH (vacuum_truncate=off, toast.vacuum_truncate=off);
"""


def test_remove_storage_parameters_strips_with_clause() -> None:
    assert _remove_storage_parameters(_TABLE_WITH_STORAGE_PARAMETERS) == _TABLE


def test_norm_ignores_storage_parameters_only_difference() -> None:
    other = "CREATE TABLE public.sentry_other (\n    id bigint NOT NULL\n);\n"
    real = f"\\connect sentry\n{_TABLE_WITH_STORAGE_PARAMETERS}\n{other}"
    state = f"\\connect sentry\n{_TABLE}\n{other}"
    assert norm(real) == norm(state)


def test_norm_still_detects_column_difference() -> None:
    changed = _TABLE_WITH_STORAGE_PARAMETERS.replace("data jsonb", "data text")
    real = f"\\connect sentry\n{changed}"
    state = f"\\connect sentry\n{_TABLE}"
    assert norm(real) != norm(state)
