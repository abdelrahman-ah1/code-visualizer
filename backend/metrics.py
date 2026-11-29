"""Prometheus metrics in the plain text exposition format, without a client library.

Counters and histograms are updated where the server already logs an event; gauges are read when /api/metrics is
scraped. One process only (like the rest of the in-memory state); see the deployment plan, phase 4, for scaling out.
"""
import math
import threading

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def _escape(value):
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(names, values, extra=()):
    pairs = list(zip(names, values)) + list(extra)
    return "{" + ",".join(f'{k}="{_escape(v)}"' for k, v in pairs) + "}" if pairs else ""


def _number(v):
    if v == math.inf:
        return "+Inf"
    f = float(v)
    return str(int(f)) if f.is_integer() else repr(f)


class Counter:
    def __init__(self, name, help_text, labels=()):
        self.name, self.help, self.labelnames = name, help_text, tuple(labels)
        self.values, self.lock = {}, threading.Lock()

    def inc(self, amount=1, **labels):
        key = tuple(str(labels.get(n, "")) for n in self.labelnames)
        with self.lock:
            self.values[key] = self.values.get(key, 0) + amount

    def get(self, **labels):
        return self.values.get(tuple(str(labels.get(n, "")) for n in self.labelnames), 0)

    def render(self):
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        with self.lock:
            items = sorted(self.values.items())
        if not items and not self.labelnames:
            items = [((), 0)]
        lines += [f"{self.name}{_labels(self.labelnames, k)} {_number(v)}" for k, v in items]
        return lines


class Histogram:
    def __init__(self, name, help_text, buckets, labels=()):
        self.name, self.help, self.labelnames = name, help_text, tuple(labels)
        self.buckets = tuple(sorted(buckets)) + (math.inf,)
        self.data, self.lock = {}, threading.Lock()   # key -> [bucket counts..., sum, count]

    def observe(self, value, **labels):
        key = tuple(str(labels.get(n, "")) for n in self.labelnames)
        with self.lock:
            row = self.data.setdefault(key, [0] * len(self.buckets) + [0.0, 0])
            for i, upper in enumerate(self.buckets):
                if value <= upper:
                    row[i] += 1
            row[-2] += value
            row[-1] += 1

    def render(self):
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        with self.lock:
            items = sorted((k, list(v)) for k, v in self.data.items())
        for key, row in items:
            for i, upper in enumerate(self.buckets):
                lines.append(f"{self.name}_bucket{_labels(self.labelnames, key, [('le', _number(upper))])} {row[i]}")
            lines.append(f"{self.name}_sum{_labels(self.labelnames, key)} {round(row[-2], 6)}")
            lines.append(f"{self.name}_count{_labels(self.labelnames, key)} {row[-1]}")
        return lines


class Gauge:
    """Read at scrape time: `read()` returns a number, or a list of (label values tuple, number)."""

    def __init__(self, name, help_text, read, labels=()):
        self.name, self.help, self.read, self.labelnames = name, help_text, read, tuple(labels)

    def render(self):
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} gauge"]
        try:
            value = self.read()
        except Exception:   # a broken reading must not break the whole scrape
            return lines
        rows = value if isinstance(value, list) else [((), value)]
        lines += [f"{self.name}{_labels(self.labelnames, k)} {_number(v)}" for k, v in rows if v is not None]
        return lines


class Registry:
    def __init__(self):
        self.metrics = []

    def add(self, metric):
        self.metrics.append(metric)
        return metric

    def counter(self, *args, **kwargs):
        return self.add(Counter(*args, **kwargs))

    def histogram(self, *args, **kwargs):
        return self.add(Histogram(*args, **kwargs))

    def gauge(self, *args, **kwargs):
        return self.add(Gauge(*args, **kwargs))

    def render(self):
        out = []
        for m in self.metrics:
            out += m.render()
        return "\n".join(out) + "\n"


registry = Registry()
runs = registry.counter("codeviz_runs_total", "Recording requests answered, by language, trace status and cache use.",
                        ("language", "status", "cache"))
run_seconds = registry.histogram("codeviz_run_duration_seconds", "Time spent recording one program (cache misses only).",
                                 (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20), ("language",))
refused = registry.counter("codeviz_refused_total", "Run requests refused before recording, by reason.", ("reason",))
errors = registry.counter("codeviz_errors_total", "Server-side failures: unhandled errors and tracer launcher failures.", ("kind",))
signups = registry.counter("codeviz_signups_total", "Invite codes redeemed.")
invites_rejected = registry.counter("codeviz_invites_rejected_total", "Invite codes refused (wrong, expired, revoked, full).")
