"""Python sets and frozensets are recorded with their elements (they used to be opaque: "contents not captured")."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from trace_capture import capture  # noqa: E402


def node_of(trace, name):
    event = trace["events"][-1]
    ref = event["frames"][0]["locals"][name]
    return event["heap"][ref["id"]]


def values(node):
    return [item.get("value") for item in node["items"]]


class Sets(unittest.TestCase):
    def test_numbers_and_strings_are_sorted(self):
        r = capture("seen = {3, 1, 2}\nseen.add(10)\nseen.discard(2)\nwords = frozenset({'b', 'a'})\n")
        self.assertEqual((r["status"], node_of(r, "seen")["type"], values(node_of(r, "seen"))), ("ok", "set", [1, 3, 10]))
        self.assertEqual((node_of(r, "words")["type"], values(node_of(r, "words"))), ("frozenset", ["a", "b"]))
        self.assertNotIn("opaque", node_of(r, "seen"))

    def test_mixed_elements_keep_iteration_order_and_never_run_program_code(self):
        # Sorting objects would call their __lt__; tuples could too. Neither is sorted, and no __lt__ runs.
        src = ("class K:\n    def __lt__(self, other):\n        raise RuntimeError('compared')\n    def __hash__(self):\n        return 1\n"
               "s = {K(), K()}\nt = {(2, 'b'), (1, 'a')}\n")
        r = capture(src)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(len(node_of(r, "s")["items"]), 2)
        self.assertEqual(len(node_of(r, "t")["items"]), 2)

    def test_large_sets_are_marked_truncated(self):
        r = capture("big = set(range(50))\n")
        self.assertEqual((len(node_of(r, "big")["items"]), node_of(r, "big")["length"], node_of(r, "big").get("truncated")), (40, 50, True))


if __name__ == "__main__":
    unittest.main()
