"""Repeat-run cache: the same program, with the same input and limits, gives the same recording, so the server answers a
repeat from memory instead of running it again. A class example opened by 100 students costs one run.

- The key is everything a run depends on: the endpoint, language, source, input, time limit, step limit, answer form
  and start line.
- Only finished answers are kept: a program that ended normally, raised, hit a step or output limit, or was refused as
  unsupported. A timeout, a cancelled run or a worker failure is never kept (the next try may well differ).
- Programs that read the clock or random numbers are never cached, so pressing Run again shows a new shuffle. Python
  reaches them only through modules, so an import of random, time, datetime, secrets, uuid or os (or a dynamic import,
  exec or eval) marks a program; C++ is marked by a call such as rand( or time( or by <random>, <chrono> or <ctime>.
  The check is a plain text search, so a mention in a comment or a string also skips the cache; that only costs a run.
- Identical runs that arrive while the first is still going wait for it instead of starting their own (a whole class
  pressing Run on the same example at once).
- Answers are kept gzip-compressed (a recording shrinks about 70 times), least recently used dropped first, within
  CODEVIZ_CACHE_MB, and for at most CODEVIZ_CACHE_HOURS (24) after the run: an older answer is never sent and is
  deleted at the next request. The cache lives in this server's memory, never on disk, so a restart, which every
  deploy does, empties it. The privacy page (backend/pages/privacy.html) says so.
"""
import asyncio
from collections import OrderedDict
import gzip
import hashlib
import json
import re
import time

# Statuses whose answer depends only on the program and its input (TRACE_FORMAT.md "status"; "limit" is /api/count's
# line limit).
KEPT_STATUSES = {"ok", "error", "trace_limit", "output_limit", "unsupported", "limit"}

CLOCK_OR_RANDOM_MODULES = r"(random|_random|time|datetime|zoneinfo|secrets|uuid|os|posix|nt|importlib)"
UNSTABLE = {
    # An import line naming one of the modules anywhere (import os, random / from time import sleep), or a dynamic import.
    "python": re.compile(r"^[ \t]*(import|from)\b[^\n#]*\b" + CLOCK_OR_RANDOM_MODULES + r"\b|__import__|importlib|\b(exec|eval)\s*\(",
                         re.MULTILINE),
    "cpp": re.compile(r"\b(rand|srand|rand_r|random|srandom|drand48|lrand48|mrand48|time|clock|getpid|gettimeofday|"
                      r"clock_gettime|timespec_get|getrandom|arc4random|__rdtsc)\s*\(|"
                      r"\b(random_device|mt19937(_64)?|minstd_rand0?|default_random_engine|ranlux\w+|knuth_b|chrono)\b|"
                      r"<\s*(random|chrono|ctime|time\.h|sys/time\.h)\s*>"),
}


def unstable(language, source):
    """Does this program (probably) read the clock or random numbers, so two runs differ?"""
    pattern = UNSTABLE.get(language)
    return pattern is None or bool(pattern.search(source))


def status_of(body):
    """The run's status in an answer's JSON text. The run's own result is always the last object written (after the
    events, see trace_capture.capture), and user values are JSON strings whose quotes are escaped, so the last
    `"status":"` is the run's."""
    at = body.rfind('"status":"')
    if at < 0:
        return None
    start = at + len('"status":"')
    end = body.find('"', start)
    return body[start:end] if end > 0 else None


class RunCache:
    def __init__(self, max_bytes, max_age=24 * 3600, clock=time.monotonic):
        self.max_bytes = max(0, int(max_bytes))
        self.entry_limit = self.max_bytes // 8     # one huge answer may not push out everything else
        self.entries = OrderedDict()                # key -> (gzip bytes, when stored), least recently used first
        self.size = 0
        self.max_age = max_age
        self.clock = clock
        self.swept = clock()
        self.running = {}                           # key -> asyncio.Event set when that run is over
        self.hits = self.misses = self.waits = 0

    @property
    def on(self):
        return self.max_bytes > 0

    @staticmethod
    def key(*parts):
        return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()

    def _expire(self):
        """Delete answers older than max_age: each one looked up, and all of them at most once a minute."""
        now = self.clock()
        if now - self.swept < 60:
            return now
        self.swept = now
        for key in [k for k, (_, stored) in self.entries.items() if now - stored >= self.max_age]:
            self.size -= len(self.entries.pop(key)[0])
        return now

    def get(self, key):
        now = self._expire()
        item = self.entries.get(key)
        if item is None:
            return None
        if now - item[1] >= self.max_age:
            del self.entries[key]
            self.size -= len(item[0])
            return None
        self.entries.move_to_end(key)
        self.hits += 1
        return item[0]

    def put(self, key, packed):
        now = self._expire()
        if len(packed) > self.entry_limit or key in self.entries:
            return
        self.entries[key] = (packed, now)
        self.size += len(packed)
        while self.size > self.max_bytes and self.entries:
            _, (dropped, _) = self.entries.popitem(last=False)
            self.size -= len(dropped)

    async def lead_or_wait(self, key):
        """None when this request should look in the cache again (an identical run it waited for has ended), or an Event
        to set when its own run is over: no identical run is going, so this one runs and the others wait for it."""
        going = self.running.get(key)
        if going is not None:
            self.waits += 1
            await going.wait()
            return None
        self.misses += 1
        done = self.running[key] = asyncio.Event()
        return done

    def finish(self, key, done):
        if self.running.get(key) is done:
            del self.running[key]
        done.set()

    def status(self):
        return {"on": self.on, "entries": len(self.entries), "bytes": self.size, "max_bytes": self.max_bytes,
                "max_hours": round(self.max_age / 3600, 2), "hits": self.hits, "misses": self.misses, "waits": self.waits}


def pack(text):
    return gzip.compress(text.encode("utf-8") if isinstance(text, str) else text, 4)
