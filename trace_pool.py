"""Compact form of a finished recording (node-pool/3, see TRACE_FORMAT.md), written from a plain codeviz.trace/1.0 dict.

The Python recorder writes the compact form itself, while it runs (worker.py). The C++ recorder returns a plain dict, so
the backend turns it into the compact form here before sending it. Both produce what the viewer's reader expects
(frontend/src/parseTrace.ts, expandNodePool):

- node_pool: each distinct heap node once (compared by its full JSON text, so no hash collisions); an object that only
  changed some fields or grew its item list since its previous version is stored as {"delta_of", "set", "append"}
- frame_pool: each distinct list of stack frames once
- stdout_text / stderr_text: the final output once; each event's stdout / stderr is a length into it in UTF-16 units
  (only when every event's text is a prefix of the last one, which is how cumulative output always looks)

smaller(): the plain or the compact JSON text, whichever is shorter. A recording whose visible state is a few numbers
has nothing to share, and the compact form is then no smaller, so the plain form is sent.
"""
import json

ENCODING = "node-pool/3"


def _dumps(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def _delta(old, new):
    """`new` as a change to `old`: changed top-level fields in "set", items added at the end in "append"; None when they
    differ in more than that. The same rule as worker._delta."""
    if old.keys() != new.keys():
        return None
    delta = {}
    changed = {k: new[k] for k in new if k != "items" and old[k] != new[k]}
    if changed:
        delta["set"] = changed
    a, b = old.get("items"), new.get("items")
    if isinstance(a, list) and isinstance(b, list) and a != b:
        if len(b) <= len(a) or b[:len(a)] != a:
            return None
        delta["append"] = b[len(a):]
    elif "items" in new and a != b:
        return None
    return delta or None


def _u16(text):
    return len(text) if text.isascii() else len(text.encode("utf-16-le")) // 2


def encode(trace):
    """The compact form of `trace` (a plain recording dict), as a new dict. `trace` is not changed."""
    events = trace.get("events") or []
    pool, node_ids, last_node = [], {}, {}
    frame_pool, frame_ids = [], {}
    out_events = []
    for event in events:
        compact = dict(event)
        heap = event.get("heap")
        if isinstance(heap, dict):
            links = {}
            for oid, node in heap.items():
                text = _dumps(node)
                i = node_ids.get(text)
                if i is None:
                    i = node_ids[text] = len(pool)
                    before = last_node.get(oid)
                    delta = _delta(before[1], node) if before is not None and isinstance(node, dict) and isinstance(before[1], dict) else None
                    pool.append({"delta_of": before[0], **delta} if delta is not None else node)
                last_node[oid] = (i, node)
                links[oid] = i
            compact["heap"] = links
        if "frames" in event:
            text = _dumps(event["frames"])
            fi = frame_ids.get(text)
            if fi is None:
                fi = frame_ids[text] = len(frame_pool)
                frame_pool.append(event["frames"])
            compact["frames"] = fi
        out_events.append(compact)
    out = {k: v for k, v in trace.items() if k != "events"}
    out.update(encoding=ENCODING, node_pool=pool, frame_pool=frame_pool)
    last = events[-1] if events else None
    for key in ("stdout", "stderr"):
        final = last.get(key) if last else None
        if isinstance(final, str) and all(isinstance(e.get(key), str) and final.startswith(e[key]) for e in events):
            out[key + "_text"] = final
            for compact, event in zip(out_events, events):
                compact[key] = _u16(event[key])
    out["events"] = out_events
    return out


def decode(compact):
    """The plain recording back from encode()'s output (used by the tests; the viewer has its own reader)."""
    pool = []
    for entry in compact["node_pool"]:
        if isinstance(entry, dict) and "delta_of" in entry:
            node = dict(pool[entry["delta_of"]])
            node.update(entry.get("set", {}))
            if "append" in entry:
                node["items"] = node["items"] + entry["append"]
            pool.append(node)
        else:
            pool.append(entry)
    texts = {k: compact.get(k + "_text") for k in ("stdout", "stderr")}
    events = []
    for e in compact["events"]:
        plain = dict(e)
        if "heap" in e:
            plain["heap"] = {oid: pool[i] for oid, i in e["heap"].items()}
        if "frames" in e:
            plain["frames"] = compact["frame_pool"][e["frames"]]
        for key, text in texts.items():
            if text is not None and isinstance(e.get(key), int):
                units = text.encode("utf-16-le")[:2 * e[key]]
                plain[key] = units.decode("utf-16-le", errors="surrogatepass")
        events.append(plain)
    out = {k: v for k, v in compact.items() if k not in ("encoding", "node_pool", "frame_pool", "stdout_text", "stderr_text", "events")}
    out["events"] = events
    return out


def smaller(trace):
    """(JSON text, encoding or None): the compact form when it is shorter than the plain one, else the plain one."""
    plain = _dumps(trace)
    if not trace.get("events"):
        return plain, None
    compact = _dumps(encode(trace))
    return (compact, ENCODING) if len(compact) < len(plain) else (plain, None)
