from app.clients import get_redis


def test_redis_client_does_not_retry(test_env):
    get_redis.cache_clear()
    try:
        assert get_redis().get_retry().get_retries() == 0
    finally:
        get_redis.cache_clear()
