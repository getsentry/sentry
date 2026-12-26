from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone

from sentry.services.nodestore.base import NodeStorage
from sentry.utils.strings import compress, decompress

from .models import Node

logger = logging.getLogger("sentry")


class DjangoNodeStorage(NodeStorage):
    def delete(self, id: str) -> None:
        Node.objects.filter(id=id).delete()
        self._delete_cache_item(id)

    def _decode(self, value: bytes | None, subkey: str | None) -> Any | None:
        if value is None:
            return None

        if not value.startswith(b"{"):
            # Nodes written before nodestore switched to JSON were pickled. Unpickling
            # database contents can execute arbitrary code, so treat them as missing.
            logger.warning("nodestore.django.unsupported_format")
            return None

        try:
            return NodeStorage._decode(self, value, subkey=subkey)
        except Exception as e:
            logger.exception(str(e))
            return {}

    def _get_bytes(self, id: str) -> bytes | None:
        try:
            data = Node.objects.get(id=id).data
            return decompress(data)
        except Node.DoesNotExist:
            return None

    def _get_bytes_multi(self, id_list: list[str]) -> dict[str, bytes | None]:
        return {n.id: decompress(n.data) for n in Node.objects.filter(id__in=id_list)}

    def delete_multi(self, id_list: list[str]) -> None:
        Node.objects.filter(id__in=id_list).delete()
        self._delete_cache_items(id_list)

    def _set_bytes(self, id: str, data: Any, ttl: timedelta | None = None) -> None:
        Node.objects.update_or_create(
            id=id, defaults={"data": compress(data), "timestamp": timezone.now()}
        )

    def cleanup(self, cutoff_timestamp: datetime) -> None:
        from sentry.db.deletion import BulkDeleteQuery

        total_seconds = (timezone.now() - cutoff_timestamp).total_seconds()
        days = math.floor(total_seconds / 86400)

        BulkDeleteQuery(model=Node, dtfield="timestamp", days=days).execute()
        if self.cache:
            self.cache.clear()

    def bootstrap(self) -> None:
        # Nothing for Django backend to do during bootstrap
        pass
