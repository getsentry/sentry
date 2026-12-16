from django.db.migrations.autodetector import MigrationAutodetector

from sentry.db.postgres.table_parameters import OPTION_NAME
from sentry.new_migrations.operations import AlterModelTableParameters


class SentryMigrationAutodetector(MigrationAutodetector):
    def generate_altered_db_table_comment(self) -> None:
        # `_detect_changes` runs a fixed list of `generate_*` steps and has no hook
        # for more, so the table parameters step runs right after this one.
        # `tests/sentry/new_migrations/monkey/test_autodetector.py` fails if Django
        # stops calling it.
        super().generate_altered_db_table_comment()
        self.generate_altered_db_table_parameters()

    def generate_altered_db_table_parameters(self) -> None:
        # New models get their parameters through `CreateModel` options.
        for app_label, model_name in sorted(self.kept_model_keys):  # type: ignore[attr-defined]
            old_model_name = self.renamed_models.get((app_label, model_name), model_name)
            old_model_state = self.from_state.models[app_label, old_model_name]
            new_model_state = self.to_state.models[app_label, model_name]

            old_parameters = old_model_state.options.get(OPTION_NAME) or {}
            new_parameters = new_model_state.options.get(OPTION_NAME) or {}
            if old_parameters != new_parameters:
                self.add_operation(
                    app_label,
                    AlterModelTableParameters(name=model_name, table_parameters=new_parameters),
                )
