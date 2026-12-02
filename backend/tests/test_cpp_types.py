"""More C++ types the recorder shows: std::array, pair, tuple, bitset, optional, variant and string_view (all opaque
before); smart pointers drawn as the pointer they manage; a base-class pointer followed to the object's real type.
Expected values are worked out from each program."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS


def at_return(src):
    """main's locals and the heap at the step before `return 0;` runs."""
    r = cpp_trace.capture_cpp(src)
    line = max(i for i, text in enumerate(src.split("\n")) if text.strip() == "return 0;") + 1
    event = next(e for e in r["events"] if e["line"] == line and e["frames"][-1]["function"] == "main")
    return r["status"], event["frames"][-1]["locals"], event["heap"]


def plain(value, heap, seen=()):
    """A recorded value as plain Python: lists for items, dicts for fields, the scalar otherwise."""
    if value.get("kind") != "ref":
        return value.get("value")
    if value["id"] in seen:
        return "<" + value["id"] + ">"
    node = heap[value["id"]]
    if "items" in node:
        return [plain(v, heap, seen + (value["id"],)) for v in node["items"]]
    if "fields" in node:
        return {k: plain(v, heap, seen + (value["id"],)) for k, v in node["fields"].items()}
    return {"opaque": node.get("opaque", False)}


@unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
class LibraryValueTypes(unittest.TestCase):
    def test_array_pair_tuple_bitset_optional_variant_string_view(self):
        src = ("#include <array>\n#include <utility>\n#include <tuple>\n#include <bitset>\n#include <optional>\n"
               "#include <variant>\n#include <string>\n#include <string_view>\nint main() {\n"
               "    std::array<int, 4> a = {4, 3, 2, 1};\n    a[0] = 9;\n"
               "    std::pair<int, std::string> p = {5, \"five\"};\n    std::tuple<int, double, char> t = {2, 3.5, 'x'};\n"
               "    std::bitset<8> b(0b10110001);\n    b.flip(1);\n"
               "    std::optional<int> none;\n    std::optional<int> seven = 7;\n"
               "    std::variant<int, std::string> v = 3;\n    v = std::string(\"text\");\n"
               "    std::string s = \"hello world\";\n    std::string_view word(s.data(), 5);\n"
               "    return 0;\n}\n")
        status, loc, heap = at_return(src)
        self.assertEqual(status, "ok")
        got = {k: plain(v, heap) for k, v in loc.items()}
        self.assertEqual(got["a"], [9, 3, 2, 1])
        self.assertEqual(got["p"], {"first": 5, "second": "five"})
        self.assertEqual(got["t"], {"[0]": 2, "[1]": 3.5, "[2]": "x"})
        self.assertEqual(got["b"], [1, 1, 0, 0, 1, 1, 0, 1])           # 0b10110011, bit 0 first (as b[0] indexes)
        self.assertEqual((got["none"], got["seven"]), ({"has_value": False}, {"value": 7}))
        self.assertEqual(got["v"], {"index": 1, "value": "text"})
        self.assertEqual(got["word"], "hello")
        self.assertEqual(heap[loc["a"]["id"]]["type"], "std::array")
        self.assertEqual(heap[loc["b"]["id"]]["type"], "std::bitset")


@unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
class Pointers(unittest.TestCase):
    def test_unique_ptr_list_is_drawn_like_a_raw_pointer_list(self):
        src = ("#include <memory>\nstruct Node { int v; std::unique_ptr<Node> next; };\nint main() {\n"
               "    auto head = std::make_unique<Node>();\n    head->v = 1;\n    head->next = std::make_unique<Node>();\n"
               "    head->next->v = 2;\n    return 0;\n}\n")
        status, loc, heap = at_return(src)
        self.assertEqual((status, sorted(n["type"] for n in heap.values())), ("ok", ["Node", "Node"]))
        self.assertEqual(plain(loc["head"], heap), {"v": 1, "next": {"v": 2, "next": None}})

    def test_shared_ptr_copies_point_at_one_object(self):
        src = ("#include <memory>\nstruct T { int k; std::shared_ptr<T> left; };\nint main() {\n"
               "    auto root = std::make_shared<T>();\n    root->k = 2;\n    root->left = std::make_shared<T>();\n"
               "    root->left->k = 1;\n    auto alias = root->left;\n    return 0;\n}\n")
        status, loc, heap = at_return(src)
        self.assertEqual(status, "ok")
        self.assertEqual(heap[loc["root"]["id"]]["fields"]["left"]["id"], loc["alias"]["id"])

    def test_a_base_class_pointer_leads_to_the_real_object(self):
        src = ("struct Shape { int id; virtual ~Shape() {} };\nstruct Circle : Shape { double r; };\nint main() {\n"
               "    Circle c;\n    c.id = 1;\n    c.r = 2.5;\n    Shape* s = &c;\n    return 0;\n}\n")
        status, loc, heap = at_return(src)
        self.assertEqual((status, loc["s"]["id"]), ("ok", loc["c"]["id"]))
        self.assertEqual(heap[loc["c"]["id"]]["type"], "Circle")


if __name__ == "__main__":
    unittest.main()
