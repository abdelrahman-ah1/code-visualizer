# Demos

Four short demos, about ten minutes in all, each showing one idea. Every "you should see" below is checked on every
push by `frontend/tests/demo.spec.ts`, which follows these steps exactly. If a demo and that test ever disagree, the
test fails, so what is written here is what the app does. Steps marked *optional* are not covered by that test.

## From a clean checkout

You need Python 3.12 and Node 22.12 or newer. Demos 1, 2 and 4 open recordings bundled with the app; demo 3 records a
program, so it needs the backend. Recording C++ yourself also needs `g++` and `gdb` (Linux, or WSL on Windows: see
`WSL_SETUP.md`).

```sh
git clone https://github.com/abdelrahman-ah1/code-visualizer.git
cd code-visualizer
python3.12 -m venv .venv            # Windows: py -3.12 -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

In a second terminal, from the same folder:

```sh
cd frontend
npm ci
npm run dev
```

Open http://127.0.0.1:5173. The editor panel's badge says **Backend online** when both halves are running. CI starts
from a fresh checkout with these same install commands.

## Demo 1: two names, one list

```python
a = [1]
b = a
b.append(2)
```

1. On the first screen, click the card **Two names, one list**.
2. Press **Last**. You should see "What this step did" say `list o1 grew from 1 to 2 items (added 2)`, and the diagram
   show a single list with an arrow into it from `a` and another from `b`.
3. Press **Previous**. "What this step did" says `b now refers to list o1`: line 2 copied the reference, not the list.
4. Press **Simple view** (top right). The same change now reads `b now refers to the same list as a`, without IDs.
   Press **Simple view** again to go back.

The idea: assignment shares an object, so a change made through one name shows through the other.

## Demo 2: a linked list, a breakpoint and a cycle

```python
class Node:
    def __init__(self, value, next=None):
        self.value = value
        self.next = next
head = Node(1, Node(2, Node(4)))
prev = head.next
new = Node(3, prev.next)
prev.next = new
head.value = 10
tail = new.next
tail.next = head
```

1. Click the card **Linked list insert**.
2. In the Source panel, click line number **8** to set a breakpoint, then press **Breakpoint ▸**. You should see
   `Breakpoint · line 8`. The list still reads 1 (head) → 2 (prev) → 4 → None; node 3 (`new`) already exists and points
   at 4, but no node links to it yet.
3. Press **Next**: line 8 has now run. "What this step did" says `o2.next now points to Node o4 (was o1)` (node 3 is
   `o4`), and the list reads 1 (head) → 2 (prev) → 3 (new) → 4 → None.
4. Press **Last**. The last lines changed the head's value and pointed the tail back at the head, so the list is now a
   cycle: 4 (tail) → 10 (head) → 2 (prev) → 3 (new) → back to 4.

The diagram's text summaries quoted here are also what a screen reader announces.

## Demo 3: record your own program, then follow it

```python
memo = {}

def fib(n):
    if n in memo:
        return memo[n]
    if n < 2:
        return n
    result = fib(n - 1) + fib(n - 2)
    memo[n] = result
    return result

answer = fib(8)
print(answer)
```

1. In **Write code**, choose **Example program → 18 fibonacci memo** and press **Run and record**. The editor folds
   away and the recording opens at its first step.
2. Click line number **9** (`memo[n] = result`) to set a breakpoint.
3. Open the **Watch** tab, type `result` and press **Add watch**.
4. Press **Breakpoint ▸** again and again. Each stop is just before line 9 stores a result, deepest call first. You should
   see the watch show `1`, `2`, `3`, `5`, `8`, `13`, `21`: the Fibonacci numbers for n = 2 to 8, each computed once
   because the memo answers every repeated call.
5. Press **Last**. The stdout panel shows `21`.

*Optional:* change `fib(8)` to `fib(10)` in the editor (open it with the editor panel's toggle) and record again;
press Shift + ↑ to step out of a call; try the **Predict** tab, which asks what comes next before showing it.

## Demo 4: a C++ use after free, found and explained

```cpp
#include <iostream>
struct Node { int v; Node* next; };
int main() {
    Node* n = new Node{1, nullptr};
    delete n;
    std::cout << n->v << "\n";
    return 0;
}
```

1. Click the card **C++ use after free**. The **Findings** tab opens by itself: `Memory used after it was freed (read
   of 4 bytes); freed on line 5, allocated on line 4`. It comes from AddressSanitizer, which runs the same program a
   second time, separately from the step-by-step recording.
2. Press **Next** twice (Step 3 of 5, just after `delete n;`). "What this step did" says `Node o1 was freed (delete).
   Pointers to it are now dangling`, and the diagram marks the node `(freed)` while `n` still points at it. The next
   line reads through that dangling pointer.

*Optional, needs `g++` and `gdb`:* the card also put the program in the editor, with the language set to C++; press
**Run and record** to record it live. A live recording carries the same finding.

## Share a recording (optional)

With any recording open, press **Save or share**, then **Export session (.html)**. The saved file replays offline in any browser, with no
backend and no network access (`frontend/tests/session.spec.ts` checks this). It contains the code, every recorded
value and the output, so share it only where that is fine.

## How this stays reproducible

- `frontend/tests/demo.spec.ts` performs demos 1 to 4 and checks each "you should see".
- `python3.12 make_examples.py --check` re-records every bundled Python example and fails if any differs from the
  committed file, so the recordings these demos open are exactly what today's tracer produces. The C++ examples are
  checked step by step with three g++ versions by `backend/tests/test_cpp_steps.py`.
- CI (`.github/workflows/ci.yml`) runs all of this from a fresh checkout on every push.
