from tools.migrations.compare import _remove_set_compression, norm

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


_OTHER_TABLE = """\
CREATE TABLE public.sentry_other (
    id bigint NOT NULL
);
"""


def _with_parameters(parameters: str) -> str:
    return _TABLE.replace("\n);\n", f"\n)\nWITH ({parameters});\n")


def test_norm_ignores_storage_parameter_order() -> None:
    real = f"\\connect sentry\n{_with_parameters('vacuum_truncate=false, fillfactor=70')}"
    state = f"\\connect sentry\n{_with_parameters('fillfactor=70, vacuum_truncate=false')}"
    assert norm(real) == norm(state)


def test_norm_detects_storage_parameter_difference() -> None:
    real = f"\\connect sentry\n{_with_parameters('fillfactor=70')}"
    state = f"\\connect sentry\n{_TABLE}"
    assert norm(real) != norm(state)


def test_norm_ends_table_at_storage_parameters() -> None:
    dump = f"\\connect sentry\n{_with_parameters('fillfactor=70')}\n{_OTHER_TABLE}"
    plain = f"\\connect sentry\n{_TABLE}\n{_OTHER_TABLE}"
    # The table after the WITH clause stays a separate block.
    assert norm(dump)["sentry"].replace("\nWITH (fillfactor=70);", "") == norm(plain)["sentry"]
