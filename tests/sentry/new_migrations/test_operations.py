from django.db import models
from django.db.migrations.state import ModelState, ProjectState
from django.db.migrations.writer import OperationWriter

from sentry.new_migrations.operations import AlterModelTableParameters


def _state(options: dict[str, object]) -> ProjectState:
    state = ProjectState()
    state.add_model(
        ModelState(
            "testapp", "Payload", [("id", models.AutoField(primary_key=True))], options=options
        )
    )
    return state


def test_state_forwards_sets_parameters() -> None:
    state = _state({})
    AlterModelTableParameters("Payload", {"fillfactor": 70}).state_forwards("testapp", state)
    assert state.models["testapp", "payload"].options["db_table_parameters"] == {"fillfactor": 70}


def test_state_forwards_removes_empty_parameters() -> None:
    state = _state({"db_table_parameters": {"fillfactor": 70}})
    AlterModelTableParameters("Payload", {}).state_forwards("testapp", state)
    assert "db_table_parameters" not in state.models["testapp", "payload"].options


def test_serialize() -> None:
    operation = AlterModelTableParameters("payload", {"vacuum_truncate": False})
    source, imports = OperationWriter(operation, indentation=0).serialize()
    assert imports == {"import sentry.new_migrations.operations"}
    assert source == (
        "sentry.new_migrations.operations.AlterModelTableParameters(\n"
        "    name='payload',\n"
        "    table_parameters={'vacuum_truncate': False},\n"
        "),"
    )
