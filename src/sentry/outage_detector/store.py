from django.conf import settings
from sentry_redis_tools.clients import RedisCluster, StrictRedis

from sentry.utils import redis

type Client = RedisCluster[str] | StrictRedis[str]


def redis_client() -> Client:
    return redis.redis_clusters.get(settings.SENTRY_DEPENDENCY_HEALTH_REDIS_CLUSTER)
