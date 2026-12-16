from django.db import models


class TestTable(models.Model):
    payload = models.TextField()

    class Meta:
        db_table_parameters = {
            "autovacuum_vacuum_scale_factor": 0.05,
            "toast.vacuum_truncate": False,
            "vacuum_index_cleanup": "off",
        }
