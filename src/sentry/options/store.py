from __future__ import annotations

import dataclasses
import logging
from random import random
from time import time
from typing import TYPE_CHECKING, Any, cast

from django.conf import settings
from django.core.cache.backends.base import BaseCache
from django.db.utils import OperationalError, ProgrammingError
from django.utils import timezone
from sentry_sdk.integrations.logging import ignore_logger_for_events

from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.options.manager import UpdateChannel, _validate_write_channel
from sentry.utils.types import Type

if TYPE_CHECKING:
    from django.utils.connection import ConnectionProxy

    from sentry.models.options import ControlOption, Option

CACHE_FETCH_ERR = "Unable to fetch option cache for %s"
CACHE_UPDATE_ERR = "Unable to update option cache for %s"

OPTIONS_LOGGER_NAME = "sentry.options_store"

logger = logging.getLogger(OPTIONS_LOGGER_NAME)
# Our SDK logging integration will create a circular dependency due to its
# reliance on options, so we need to ignore it.
ignore_logger_for_events(OPTIONS_LOGGER_NAME)


@dataclasses.dataclass
class GroupingInfo:
    # Name of the group of options to include this option in
    name: str
    # Order of the option within the group
    order: int


@dataclasses.dataclass
class Key:
    name: str
    default: Any
    type: Type[Any]
    flags: int
    ttl: int
    grace: int
    cache_key: str
    grouping_info: GroupingInfo | None

    def has_any_flag(self, flags: set[int]) -> bool:
        """
        Returns true if the option is registered with at least one
        of the flags passed as argument.
        """
        assert flags, "Flags must be provided to check the option."
        for f in flags:
            if self.flags & f:
                return True

        return False


def _make_cache_value(key: Key, value: object) -> tuple[object, int, int]:
    now = int(time())
    return (value, now + key.ttl, now + key.ttl + key.grace)


LOGGING_SAMPLE_RATE = 0.0001


def _require_self_hosted() -> None:
    if not settings.SENTRY_SELF_HOSTED:
        raise RuntimeError("The global option store is self-hosted only")


class OptionsStore:
    """
    Abstraction for the Option storage logic that should be driven
    by the OptionsManager.

    OptionsStore validates write channels but does not validate option values.
    Direct callers must validate their data; OptionsManager provides the normal
    option validation and permissions.
    """

    def __init__(
        self, cache: BaseCache | ConnectionProxy[BaseCache] | None = None, ttl: int | None = None
    ) -> None:
        self.cache = cache
        self.ttl = ttl
        self.flush_local_cache()

    @property
    def model(self) -> type[Option] | type[ControlOption]:
        return self.model_cls()

    @classmethod
    def model_cls(cls) -> type[Option] | type[ControlOption]:
        _require_self_hosted()
        from sentry.models.options import ControlOption, Option
        from sentry.silo.base import SiloMode

        if SiloMode.get_current_mode() == SiloMode.CONTROL:
            return ControlOption
        return Option

    def get(self, key: Key, silent: bool = False) -> object | None:
        """
        Fetches a value from the options store.
        """
        result = self.get_cache(key, silent=silent)
        if result is not None:
            return result

        should_log = random() < LOGGING_SAMPLE_RATE
        if should_log:
            # Log some percentage of our cache misses for option retrieval to
            # help triage excessive queries against the store.
            logger.info(
                "sentry_options_store.cache_miss",
                extra={"key": key.name, "cache_configured": self.cache is not None},
            )

        result = self.get_store(key, silent=silent)
        if result is not None:
            return result

        # As a last ditch effort, let's hope we have a key
        # in local cache that's possibly stale
        return self.get_local_cache(key, force_grace=True)

    def get_cache(self, key: Key, silent: bool = False) -> object | None:
        """
        First check against our local in-process cache, falling
        back to the network cache.
        """
        assert self.cache is not None, (
            f"Option '{key.name}' requested before cache initialization, "
            "which could result in excessive store queries"
        )

        value = self.get_local_cache(key)
        if value is not None:
            return value

        cache: BaseCache | ConnectionProxy[BaseCache] | None = self.cache
        if cache is None:
            return None

        cache_key = key.cache_key
        try:
            value = cache.get(cache_key)
        except Exception:
            if not silent:
                logger.warning(CACHE_FETCH_ERR, key.name, extra={"key": key.name}, exc_info=True)
            value = None

        if value is not None and key.ttl > 0:
            self._local_cache[cache_key] = _make_cache_value(key, value)

        return value

    def get_local_cache(self, key: Key, force_grace: bool = False) -> object | None:
        """
        Attempt to fetch a key out of the local cache.

        If the key exists, but is beyond expiration, we only
        return it if grace=True. This forces the key to be returned
        in a disaster scenario as long as we're still holding onto it.
        This allows the OptionStore to pave over potential network hiccups
        by returning a stale value.
        """
        _require_self_hosted()
        try:
            value, expires, grace = self._local_cache[key.cache_key]
        except KeyError:
            return None

        now = int(time())

        # Key is within normal expiry window, so just return it
        if now < expires:
            return value

        # If we're able to accept within grace window, return it
        if force_grace and now < grace:
            return value

        # Let's clean up values if we're beyond grace.
        if now > grace:
            try:
                del self._local_cache[key.cache_key]
            except KeyError:
                # This could only exist in a race condition
                # where another thread has already deleted this key,
                # but we'll guard ourselves against it Justin Case.
                # In this case, it's also possible that another thread
                # has updated the value at this key, causing us to evict
                # it prematurely. This isn't ideal, but not terrible
                # since I don't want to introduce locking to prevent this.
                # Even if it did happen, the consequence is just another
                # network hop.
                pass

        # If we're outside the grace window, even if we ask for it
        # in grace, too bad. The value is considered bad.
        return None

    def get_store(self, key: Key, silent: bool = False) -> object | None:
        """
        Attempt to fetch value from the database. If successful,
        also set it back in the cache.

        Returns None in both cases, if the key doesn't actually exist,
        or if we errored fetching it.

        NOTE: This behavior should probably be improved to differentiate
        between a miss vs error, but not worth it now since the value
        is limited at the moment.
        """
        # Read the model once: it follows the current silo mode, which another thread
        # can switch between the query and the except clause.
        model = self.model
        try:
            # NOTE: To greatly reduce test bugs due to cache leakage, we don't enforce cross db constraints
            # because in practice the option query is consistent with the process level silo mode.
            # If you do change the way the option class model is picked, keep in mind it may not be deeply
            # tested due to the core assumption it should be stable per process in practice.
            with in_test_hide_transaction_boundary():
                value = model.objects.get(key=key.name).value
        except (model.DoesNotExist, ProgrammingError, OperationalError):
            value = None
        except Exception:
            if settings.SENTRY_OPTIONS_COMPLAIN_ON_ERRORS:
                raise
            elif not silent:
                logger.exception("option.failed-lookup", extra={"key": key.name})
            value = None
        else:
            # we only attempt to populate the cache if we were previously
            # able to successfully talk to the backend
            # NOTE: There is definitely a race condition here between updating
            # the store and the cache
            try:
                self.set_cache(key, value)
            except Exception:
                if not silent:
                    logger.warning(
                        CACHE_UPDATE_ERR, key.name, extra={"key": key.name}, exc_info=True
                    )
        return value

    def get_last_update_channel(self, key: Key) -> UpdateChannel | None:
        """
        Gets the update channel recorded for the stored option.
        """
        model = self.model
        try:
            option = model.objects.get(key=key.name)
        except model.DoesNotExist:
            return None

        return UpdateChannel(option.last_updated_by)

    def set(self, key: Key, value: object, channel: UpdateChannel) -> bool | None:
        """
        Store a value in the option store. Value must get persisted to database first,
        then attempt caches. If it fails database, the entire operation blows up.
        If cache fails, we ignore silently since it'll get repaired later by sync_options.
        A boolean is returned to indicate if the network cache was set successfully.
        """
        _validate_write_channel(channel)
        assert self.cache is not None, "cache must be configured before mutating options"

        self.set_store(key, value, channel)
        return self.set_cache(key, value)

    def set_store(self, key: Key, value: object, channel: UpdateChannel) -> None:
        _validate_write_channel(channel)
        self.model.objects.update_or_create(
            key=key.name,
            defaults={
                "value": value,
                "last_updated": timezone.now(),
                "last_updated_by": channel.value,
            },
        )

    def set_cache(self, key: Key, value: object) -> bool | None:
        _require_self_hosted()
        if self.cache is None:
            return None

        cache_key = key.cache_key

        if key.ttl > 0:
            self._local_cache[cache_key] = _make_cache_value(key, value)

        try:
            self.cache.set(cache_key, value, self.ttl)
            return True
        except Exception:
            logger.warning(CACHE_UPDATE_ERR, key.name, extra={"key": key.name}, exc_info=True)
            return False

    def delete(self, key: Key) -> bool:
        """
        Remove key out of option stores. This operation must succeed on the
        database first. If database fails, an exception is raised.
        If database succeeds, caches are then allowed to fail silently.
        A boolean is returned to indicate if the network deletion succeeds.
        """
        assert self.cache is not None, "cache must be configured before mutating options"

        self.delete_store(key)
        return self.delete_cache(key)

    def delete_store(self, key: Key) -> None:
        self.model.objects.filter(key=key.name).delete()

    def delete_cache(self, key: Key) -> bool:
        _require_self_hosted()
        cache_key = key.cache_key
        try:
            del self._local_cache[cache_key]
        except KeyError:
            pass

        try:
            cast(BaseCache, self.cache).delete(cache_key)
            return True
        except Exception:
            logger.warning(CACHE_UPDATE_ERR, key.name, extra={"key": key.name}, exc_info=True)
            return False

    def clean_local_cache(self) -> None:
        """
        Iterate over our local cache items, and
        remove the keys that are beyond their grace time.
        """
        to_expire = []
        now = int(time())

        try:
            for k, (_, _, grace) in self._local_cache.items():
                if now > grace:
                    to_expire.append(k)
        except RuntimeError:
            # It's possible for the dictionary to be mutated in another thread
            # while iterating, but this case is rare, so instead of making a
            # copy and iterating that, it's more efficient to just let it fail
            # gracefully. It'll just get re-run later.
            return

        for k in to_expire:
            try:
                del self._local_cache[k]
            except KeyError:
                # This could only exist in a race condition
                # where another thread has already deleted this key,
                # but we'll guard ourselves against it Justin Case.
                pass

    def flush_local_cache(self) -> None:
        """
        Empty store's local in-process cache.
        """
        self._local_cache: dict[str, tuple[object, int, int]] = {}

    def maybe_clean_local_cache(self, **kwargs: object) -> None:
        # Periodically force an expire on the local cache.
        # This cleanup is purely to keep memory low and garbage collect
        # old values. It's not required to run to keep things consistent.
        # Internally, if an option is fetched and it's expired, it gets
        # evicted immediately. This is purely for options that haven't
        # been fetched since they've expired.
        if not self._local_cache:
            return
        if random() < 0.25:
            self.clean_local_cache()

    def close(self) -> None:
        self.clean_local_cache()

    def set_cache_impl(self, cache: BaseCache | ConnectionProxy[BaseCache]) -> None:
        self.cache = cache
