# Registers the `db_table_parameters` Meta option. It has to run before any model
# that uses the option is defined, so it stays ahead of the other imports.
from sentry.db.postgres import table_parameters as _table_parameters  # NOQA  # isort: skip

from .base import *  # NOQA
from .fields import *  # NOQA
