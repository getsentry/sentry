from io import BytesIO
from unittest.mock import Mock, call, patch

import pytest
from django.db import router
from django.test import override_settings

from sentry.backup import exports, imports
from sentry.backup.dependencies import get_model_name, skip_global_option
from sentry.backup.helpers import Printer
from sentry.backup.scopes import ExportScope, ImportScope
from sentry.backup.services.import_export.service import ImportExportService
from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.models.options import ControlOption, Option, ProjectOption


@pytest.mark.parametrize("scope", [ExportScope.Config, ExportScope.Global])
@override_settings(SENTRY_SELF_HOSTED=False)
def test_saas_excludes_global_options_before_export_dispatch(scope: ExportScope) -> None:
    dest = BytesIO()
    with (
        patch.object(exports, "sorted_dependencies", return_value=[Option, ControlOption]),
        patch.object(ImportExportService, "get_exporter_for_model", side_effect=AssertionError),
    ):
        exports._export(dest, scope, printer=Printer())
    assert dest.getvalue() == b"[]"


@pytest.mark.parametrize("scope", [ImportScope.Config, ImportScope.Global])
@override_settings(SENTRY_SELF_HOSTED=False)
def test_saas_skips_old_option_rows_before_import_dispatch(scope: ImportScope) -> None:
    printer = Mock(spec=Printer)
    src = BytesIO(
        b'[{"model":"sentry.option","pk":1,"fields":{"key":"a","value":true}},'
        b'{"model":"sentry.controloption","pk":2,"fields":{"key":"b","value":false}}]'
    )
    with (
        patch.object(imports, "is_split_db", return_value=True),
        patch.object(ImportExportService, "get_importer_for_model", side_effect=AssertionError),
    ):
        imports._import(src, scope, printer=printer)
    printer.echo.assert_has_calls(
        [
            call("Skipping self-hosted configuration model sentry.option", err=True),
            call("Skipping self-hosted configuration model sentry.controloption", err=True),
        ],
        any_order=True,
    )


@override_settings(SENTRY_SELF_HOSTED=False)
def test_global_reset_skips_options_before_deleting_other_tables() -> None:
    with (
        patch.object(imports, "reversed_dependencies", return_value=[Option, ControlOption]),
        patch.object(router, "db_for_write", side_effect=RuntimeError("stop")) as route,
        pytest.raises(RuntimeError, match="stop"),
    ):
        imports._clear_model_tables_before_import()
    route.assert_called_once_with(CellOutbox)


def test_self_hosted_keeps_options_and_saas_keeps_project_options() -> None:
    with override_settings(SENTRY_SELF_HOSTED=True):
        assert not skip_global_option(get_model_name(Option))
        assert not skip_global_option(get_model_name(ControlOption))
    with override_settings(SENTRY_SELF_HOSTED=False):
        assert not skip_global_option(get_model_name(ProjectOption))
