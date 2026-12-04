from typing import LiteralString

from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.operations.models import ModelOptionOperation
from django.db.migrations.state import ProjectState

from sentry.db.postgres.table_parameters import (
    OPTION_NAME,
    TableParameters,
    alter_table_parameters,
    get_table_parameters,
    validate_table_parameters,
)
from sentry.new_migrations.monkey.special import SafeRunSQL


def to_jsonb(table: LiteralString, column: LiteralString) -> SafeRunSQL:
    """
    Returns a SafeRunSQL operation that converts a column from text to jsonb in-place.
    Use inside SeparateDatabaseAndState.database_operations.
    """
    return SafeRunSQL(
        f"ALTER TABLE {table} ALTER COLUMN {column} TYPE jsonb USING {column}::jsonb;",
        reverse_sql=f"ALTER TABLE {table} ALTER COLUMN {column} TYPE text;",
        hints={"tables": [table]},
    )


class AlterModelTableParameters(ModelOptionOperation):
    """
    Changes a model's `Meta.db_table_parameters`. `makemigrations` generates it.
    """

    def __init__(self, name: str, table_parameters: TableParameters) -> None:
        validate_table_parameters(table_parameters)
        self.table_parameters = dict(table_parameters)
        super().__init__(name)

    def deconstruct(self) -> tuple[str, list[object], dict[str, object]]:
        kwargs: dict[str, object] = {
            "name": self.name,
            "table_parameters": self.table_parameters,
        }
        return (self.__class__.__qualname__, [], kwargs)

    def state_forwards(self, app_label: str, state: ProjectState) -> None:
        # Models without parameters have no option at all, so an empty value removes
        # it instead of storing `{}`, which would look like a change to makemigrations.
        state.alter_model_options(
            app_label,
            self.name_lower,
            {OPTION_NAME: self.table_parameters} if self.table_parameters else {},
            option_keys=[OPTION_NAME],
        )

    def database_forwards(
        self,
        app_label: str,
        schema_editor: BaseDatabaseSchemaEditor,
        from_state: ProjectState,
        to_state: ProjectState,
    ) -> None:
        new_model = to_state.apps.get_model(app_label, self.name)
        if self.allow_migrate_model(schema_editor.connection.alias, new_model):
            old_model = from_state.apps.get_model(app_label, self.name)
            alter_table_parameters(
                schema_editor,
                new_model,
                get_table_parameters(old_model),
                get_table_parameters(new_model),
            )

    def database_backwards(
        self,
        app_label: str,
        schema_editor: BaseDatabaseSchemaEditor,
        from_state: ProjectState,
        to_state: ProjectState,
    ) -> None:
        self.database_forwards(app_label, schema_editor, from_state, to_state)

    def describe(self) -> str:
        return f"Alter {self.name} table parameters"

    @property
    def migration_name_fragment(self) -> str:
        return f"alter_{self.name_lower}_table_parameters"
