from django.db import models
from django.utils import timezone

from sentry.backup.scopes import RelocationScope
from sentry.db.models import BaseModel, cell_silo_model, sane_repr


@cell_silo_model
class Node(BaseModel):
    __relocation_scope__ = RelocationScope.Excluded

    id = models.CharField(max_length=40, primary_key=True)
    data = models.TextField()
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    __repr__ = sane_repr("timestamp")

    class Meta:
        app_label = "nodestore"
