import secrets
from collections.abc import Iterator
from contextlib import contextmanager

from redis import Redis

from app.config import settings

redis = Redis.from_url(settings.redis_url)
LOCK_TTL = 900  # seconds; also the RQ job timeout, so a crashed worker can't hold it forever

# Delete only if we still own it; a plain DEL could free a lock that expired and was re-taken.
_release = redis.register_script(
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"
)


def lock_key(project_id: int) -> str:
    return f"lock:project:{project_id}"


@contextmanager
def project_lock(project_id: int) -> Iterator[bool]:
    token = secrets.token_hex(16)
    acquired = bool(redis.set(lock_key(project_id), token, nx=True, ex=LOCK_TTL))
    try:
        yield acquired
    finally:
        if acquired:
            _release(keys=[lock_key(project_id)], args=[token])
