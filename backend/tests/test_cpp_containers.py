"""C++ library containers do not leak their internals into the diagram as raw "untyped block" bytes.

A deque's chunks, an unordered_map's element nodes, a list's later nodes are reached only through the container's own
blocks. They belong to the container, so the diagram shows the container and nothing beside it. A block the program
itself lost is still drawn.
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS


def heap_at_return(src):
    """The heap at the step before main's `return 0;` runs (containers still alive)."""
    r = cpp_trace.capture_cpp(src)
    line = max(i for i, text in enumerate(src.split("\n")) if text.strip() == "return 0;") + 1
    event = next(e for e in r["events"] if e["line"] == line and e["frames"][-1]["function"] == "main")
    return r["status"], [n["type"] for n in event["heap"].values()]


@unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
class LibraryInternals(unittest.TestCase):
    def test_containers_show_no_raw_blocks(self):
        src = ("#include <deque>\n#include <list>\n#include <unordered_map>\n#include <map>\nint main() {\n"
               "    std::deque<int> d = {4, 5};\n    d.push_front(3);\n    std::list<int> l = {1, 2, 3};\n"
               "    std::unordered_map<int, int> u;\n    u[3] = 1;\n    u[7] = 2;\n    std::map<int, int> m = {{1, 2}, {3, 4}, {5, 6}};\n"
               "    return 0;\n}\n")
        status, types = heap_at_return(src)
        self.assertEqual(status, "ok")
        self.assertNotIn("untyped block", types)
        self.assertIn("std::deque", types)
        self.assertIn("std::list", types)

    def test_memory_the_program_lost_is_still_drawn(self):
        src = "int main() {\n    char* buf = new char[16];\n    buf[0] = 1;\n    buf = nullptr;\n    return 0;\n}\n"
        status, types = heap_at_return(src)
        self.assertEqual((status, types.count("untyped block")), ("ok", 1))

    def test_a_program_object_a_container_points_to_stays_a_program_object(self):
        src = ("#include <vector>\nstruct Node { int v; };\nint main() {\n    std::vector<Node*> v;\n"
               "    v.push_back(new Node{7});\n    Node* keep = v[0];\n    v.pop_back();\n    return 0;\n}\n")
        status, types = heap_at_return(src)
        self.assertEqual(status, "ok")
        self.assertIn("Node", types)


if __name__ == "__main__":
    unittest.main()
