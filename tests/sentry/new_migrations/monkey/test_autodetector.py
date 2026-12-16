from django.db import models
from django.db.migrations.operations import CreateModel
from django.db.migrations.state import ModelState, ProjectState

from sentry.new_migrations.monkey.autodetector import SentryMigrationAutodetector
from sentry.new_migrations.operations import AlterModelTableParameters


def _state(*model_states: ModelState) -> ProjectState:
    state = ProjectState()
    for model_state in model_states:
        state.add_model(model_state)
    return state


def _model(options: dict[str, object] | None = None) -> ModelState:
    return ModelState(
        "testapp", "Payload", [("id", models.AutoField(primary_key=True))], options=options
    )


def _detect(before: ProjectState, after: ProjectState) -> list[object]:
    # `_detect_changes` is what `makemigrations` runs, so this also fails if Django
    # stops calling the `generate_altered_db_table_comment` hook.
    changes = SentryMigrationAutodetector(before, after)._detect_changes()  # type: ignore[attr-defined]
    return [op for migration in changes.get("testapp", []) for op in migration.operations]


def test_added_parameters() -> None:
    parameters = {"vacuum_truncate": False}
    (operation,) = _detect(_state(_model()), _state(_model({"db_table_parameters": parameters})))
    assert isinstance(operation, AlterModelTableParameters)
    assert operation.name == "payload"
    assert operation.table_parameters == parameters


def test_removed_parameters() -> None:
    (operation,) = _detect(
        _state(_model({"db_table_parameters": {"vacuum_truncate": False}})), _state(_model())
    )
    assert isinstance(operation, AlterModelTableParameters)
    assert operation.table_parameters == {}


def test_unchanged_parameters() -> None:
    model = _model({"db_table_parameters": {"vacuum_truncate": False}})
    assert _detect(_state(model), _state(model.clone())) == []


def test_new_model_uses_create_model_options() -> None:
    parameters = {"vacuum_truncate": False}
    (operation,) = _detect(_state(), _state(_model({"db_table_parameters": parameters})))
    assert isinstance(operation, CreateModel)
    assert operation.options["db_table_parameters"] == parameters
