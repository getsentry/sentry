from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import Model, cell_silo_model, sane_repr


@cell_silo_model
class KVEntry(Model):
    """
    Storage for ``DjangoKVStorage``. All stores share this table, and each one
    keeps its rows under its own ``namespace``.
    """

    __relocation_scope__ = RelocationScope.Excluded

    namespace = models.CharField(max_length=64)
    # The "C" collation sorts by bytes, so prefix scans over a key range match
    # the byte order of Bigtable row keys.
    key = models.TextField(db_collation="C")
    value = models.BinaryField(default=b"")
    expires_at = models.DateTimeField()

    __repr__ = sane_repr("namespace", "key", "expires_at")

    class Meta:
        app_label = "kvstore"
        db_table = "kvstore_entry"
        constraints = [
            models.UniqueConstraint(
                fields=["namespace", "key"], name="kvstore_entry_namespace_key_uniq"
            ),
        ]
        indexes = [
            models.Index(fields=["expires_at"], name="kvstore_entry_expires_at_idx"),
        ]
