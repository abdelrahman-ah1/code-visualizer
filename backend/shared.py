"""State shared between API processes and runners through Redis (CODEVIZ_REDIS_URL): the job queue, runner
heartbeats, the result cache and rate limits. Without CODEVIZ_REDIS_URL none of this is used and one process does
everything, as before.

Job hand-off, all under the "codeviz:" prefix:
  1. The API LPUSHes the job envelope onto `jobs` and waits (BLPOP) on `reply:<id>` for up to QUEUE_WAIT seconds.
  2. A runner BRPOPs the job, pushes {"started": ...} to `reply:<id>`, records it, then pushes the result.
  3. If nothing has started the job in time, the API takes it back off the queue (LREM) and answers "busy". If the
     LREM finds nothing, a runner took it at that moment, and the API waits for the result as usual.
  4. A runner that dequeues a job past its `start_by` time drops it: the API has already answered.
Reply lists expire after a minute, so nothing piles up when an API process goes away mid-wait.

Redis should run with `--maxmemory-policy volatile-lru`: only keys with an expiry (cache entries, replies,
heartbeats) may be evicted, never the job queue.
"""
import json
import time
import uuid

import redis

PREFIX = "codeviz:"
JOBS = PREFIX + "jobs"
HEARTBEAT_SECONDS = 5
HEARTBEAT_TTL = 15

# Sliding-window rate limit, atomically: drop events older than the window, count, add when under the limit.
# Returns 0 when allowed, else the whole seconds until the oldest event leaves the window.
RATE_LIMIT_LUA = """
local key, now, window, limit = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
if redis.call('ZCARD', key) >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return math.max(1, math.floor(window - (now - tonumber(oldest[2]))) + 1)
end
if ARGV[5] == '0' then return 0 end
redis.call('ZADD', key, now, ARGV[4])
redis.call('EXPIRE', key, math.ceil(window) + 1)
return 0
"""


class Shared:
    poll_seconds = 3   # while a job runs, how often the API checks that its runner is still alive

    def __init__(self, url):
        self.url = url
        self.r = redis.Redis.from_url(url, socket_timeout=None, socket_connect_timeout=5, health_check_interval=30)
        self._rate_limit = self.r.register_script(RATE_LIMIT_LUA)

    def ping(self):
        try:
            return bool(self.r.ping())
        except redis.RedisError:
            return False

    # ---- API side ----
    def queue_length(self):
        return self.r.llen(JOBS)

    def submit(self, job, request_id, queue_wait, max_queue, run_seconds):
        """Hand a job to a runner and wait for its result dict. Returns {"ok": False, "code": "busy"} when the queue is
        full or no runner started it within queue_wait, and code "runner_lost" when a runner started it but no result
        came back in time."""
        if self.queue_length() >= max_queue:
            return {"ok": False, "code": "busy"}
        job_id = uuid.uuid4().hex
        reply = PREFIX + "reply:" + job_id
        envelope = json.dumps({"id": job_id, "request_id": request_id, "job": job, "start_by": time.time() + queue_wait})
        self.r.lpush(JOBS, envelope)
        first = self.r.blpop([reply], timeout=max(1, queue_wait))
        if first is None:
            if self.r.lrem(JOBS, 1, envelope):
                return {"ok": False, "code": "busy"}
            first = self.r.blpop([reply], timeout=5)   # a runner took it just now: its "started" is on the way
            if first is None:
                return {"ok": False, "code": "runner_lost"}
        message = json.loads(first[1])
        if "started" in message:
            # Wait in short steps, and give up early when the runner's heartbeat disappears (it crashed or its machine
            # went away): the user hears about it in seconds instead of at the end of the whole time budget.
            runner_key, deadline, done = PREFIX + "runner:" + str(message["started"]), time.monotonic() + run_seconds, None
            while done is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    return {"ok": False, "code": "runner_lost"}
                done = self.r.blpop([reply], timeout=max(1, min(self.poll_seconds, int(left))))
                if done is None and not self.r.exists(runner_key):
                    return {"ok": False, "code": "runner_lost"}
            message = json.loads(done[1])
        self.r.delete(reply)
        return message

    def runners(self):
        """Live runners' heartbeats (each: id, concurrency, busy, sandbox, free_disk, min_free_disk, python)."""
        keys = list(self.r.scan_iter(match=PREFIX + "runner:*", count=100))
        values = self.r.mget(keys) if keys else []
        return [json.loads(v) for v in values if v]

    # ---- runner side ----
    def next_job(self, timeout=1):
        """The next job envelope, or None after `timeout` seconds. Jobs whose start_by has passed are dropped."""
        while True:
            item = self.r.brpop([JOBS], timeout=timeout)
            if item is None:
                return None
            envelope = json.loads(item[1])
            if envelope.get("start_by", 0) >= time.time():
                return envelope
            # Too late: the API is answering "busy", or is about to. Tell it so in case it is still listening.
            self.reply(envelope["id"], {"ok": False, "code": "busy"})

    def reply(self, job_id, message):
        key = PREFIX + "reply:" + job_id
        pipe = self.r.pipeline()
        pipe.rpush(key, json.dumps(message, ensure_ascii=True))
        pipe.expire(key, 60)
        pipe.execute()

    def heartbeat(self, runner_id, info):
        self.r.set(PREFIX + "runner:" + runner_id, json.dumps(info), ex=HEARTBEAT_TTL)

    def leave(self, runner_id):
        self.r.delete(PREFIX + "runner:" + runner_id)

    # ---- shared cache and rate limits ----
    def cache_get(self, key):
        value = self.r.get(PREFIX + "cache:" + key)
        return value.decode("utf-8") if value is not None else None

    def cache_put(self, key, body, ttl):
        self.r.set(PREFIX + "cache:" + key, body.encode("utf-8"), ex=max(1, int(ttl)))

    def cache_clear(self):
        keys = list(self.r.scan_iter(match=PREFIX + "cache:*", count=500))
        if keys:
            self.r.delete(*keys)

    def rate_limit_hit(self, name, key, limit, window, count=True):
        return int(self._rate_limit(keys=[f"{PREFIX}rl:{name}:{key}"],
                                    args=[time.time(), window, limit, uuid.uuid4().hex, "1" if count else "0"]))


class SharedRateLimiter:
    """Same interface as backend.auth.RateLimiter, counted in Redis so every API process sees the same limits."""

    def __init__(self, shared, name, limit, window):
        self.shared, self.name, self.limit, self.window = shared, name, limit, window

    def hit(self, key, now=None):
        return self.shared.rate_limit_hit(self.name, key, self.limit, self.window)

    def blocked(self, key, now=None):
        return self.shared.rate_limit_hit(self.name, key, self.limit, self.window, count=False)

    def clear(self):
        keys = list(self.shared.r.scan_iter(match=f"{PREFIX}rl:{self.name}:*", count=500))
        if keys:
            self.shared.r.delete(*keys)
