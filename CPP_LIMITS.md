# C++ support: what it covers and what it does not (Milestone 5)

See WSL_SETUP.md for Windows (WSL2). Run C++ with the Language selector set to C++. There is no automatic language detection yet (deferred).
Needs `g++` and `gdb` (and `objdump`, which comes with g++) on the machine running the backend. Verified on Linux: Ubuntu 22.04
(g++ 11.4, gdb 12.1) when Milestone 5 was built, and Ubuntu 24.04 (gdb 15.1 with g++ 11 to 14) since; see "Compiler and debugger
versions" below for what each covers.
Windows and macOS (especially Apple Silicon, where gdb is hard to set up) are NOT verified. On Windows, use WSL.

## How a run works
1. Static scan (heuristic text match): rejects threads, fork/system/exec, sockets, inline asm, and `#include "..."`.
2. Compile with `-g -O0 -fno-inline -std=c++17 -Wall -Wextra`. Compiler errors and warnings become Findings with a line.
3. Two runs in parallel: (a) gdb steps the program line by line and records the trace; (b) a separate native run with
   AddressSanitizer + UndefinedBehaviorSanitizer + LeakSanitizer.

## Compiler and debugger versions
The tracer uses the `g++` on PATH, or the one named in `CODEVIZ_GPP` (likewise `CODEVIZ_GDB`, `CODEVIZ_OBJDUMP`).
Which steps a recording contains must not depend on the version: `backend/tests/test_cpp_steps.py` checks every bundled
example against its recording, and CI runs it with g++ 11, 13 and 14.
Two version effects the tracer corrects for:
- g++ 13 and later tag calls with a DWARF "discriminator", and gdb then drops the line-table entry that starts the rest
  of the caller's line after a call returns (in `return n * fact(n - 1);`, the multiplication). The tracer reads the
  program's own line table with `objdump --dwarf=decodedline` and stops there anyway (a one-off breakpoint on the
  return address). g++ 11 did the same on lines with an `if`/`else` on one line, which this also fixes.
- When library code has debug information (libstdc++ templates such as `std::string`, or the C library when the
  `libc6-dbg` package is installed), gdb steps into it. The tracer runs back out and no longer records the line it
  returns to as a second step.
  At a function's closing brace these stops are kept on purpose: they show library objects after their destructors ran
  (for example a vector whose buffer was released).
Without `objdump` the first correction is skipped and the step back into the caller can be missing with g++ 13+.

What was checked, on Ubuntu 24.04 with gdb 15.1: the full backend test suite with g++ 13 and g++ 11; the step test with
g++ 11, 12, 13 and 14; and 45 of the 46 C++ programs in the repository (examples and test programs) give identical steps
with all four. Not yet checked: the two corrections with gdb 12 (Ubuntu 22.04).
Known difference: with g++ 12 only, `backend/tests/cpp_programs/hash_chain.cpp` gets extra steps on line 9
(`t->buckets[i] = new Entry{k, v, t->buckets[i]};`, a `new` that copies a `std::string`): g++ 12 marks part of that line
as the function's closing line, and the recording shows a return and a new call that did not happen. It was already so
before the corrections above. g++ 12 is not the default compiler of Ubuntu 22.04 (g++ 11) or 24.04 (g++ 13).

## The program runs more than once
A normal run executes your program twice, at the same time: once under gdb (the recording) and once natively with the sanitizers
(the memory check), with the same stdin. Each run gets its own empty working folder (run_trace and run_san inside a temporary
folder), so files written with relative names do not collide and the program cannot see the tool's own files by relative path.
Tested: examples 10_writes_a_file appends one line to notes.txt and each run counts 1 line.
Still possible twice: files written with absolute paths (for example /tmp/x), network calls, and anything outside the folders.
Both runs also consume CPU at once. Only the recording's stdout is shown. The warning sits next to the Run button for every C++ run.
If the program is not safe to run twice, do not run it here.

## Error coverage (tested = a test in backend/tests/test_cpp.py runs it for real)
| Problem | Result | Tested |
|---|---|---|
| Syntax/type error | status error, CompileError, line shown, no trace | yes |
| Missing system header | status unsupported | yes |
| Threads, fork, system, sockets | unsupported, never compiled | yes |
| Null dereference, bad pointer (SIGSEGV), SIGFPE, abort | partial trace up to the crash, exception event, status error | yes |
| Uncaught C++ exception | status error with exception type and message | yes |
| Caught exception | status ok, exception event in the trace | yes |
| Use after free, double free | Finding from ASan with allocation and free lines; freed block marked in Heap | yes |
| Heap/stack/global buffer overflow | Finding from ASan | yes (heap, stack) |
| Signed overflow, bad shift, null member access | Finding from UBSan | yes |
| Memory leak | Finding from LSan | yes |
| Infinite loop | timeout, stuck line reported | yes |
| Runaway recursion | trace_limit (frame depth) | yes |
| Huge program output | output_limit | yes |
| Uninitialised reads | NOT detected (only some compiler warnings) | n/a |
| Logic bugs (wrong answer) | NOT detected | n/a |
| Global overflow, UBSan beyond the common cases | not individually tested | no |

Four different things, kept apart: compiler diagnostics (before running), runtime failures (partial trace kept),
unsupported visualization (opaque nodes, truncation markers), and undetectable logic bugs (never reported).

## Lifetime tracking limits
- "Freed" is observed: breakpoints on operator new/delete/malloc/free after main starts. Not inferred.
- malloc, calloc and free count only when the program's own code calls them: a malloc made inside the C library (by
  fopen, for example) is the library's, even when the library's debug symbols are installed.
- Not tracked: memory allocated before main, custom allocators, realloc, arena/pool allocations.
- Pointers into the middle of a block get an approximate node.
- Stack object IDs are tied to the call-stack frame, so a reused stack slot gets a new ID.
- Uninitialised locals show whatever the memory holds. A local is hidden until its declaration line has run.
- Functions that fit on one line produce no return event. Return values are captured for scalars, pointers, bool, enum only.
- Sanitizer findings come from the separate checker run, not the traced run. ASan stops at its first fatal error.
  The checker is skipped when compilation fails.

## Visualization limits
std::string and std::string_view are shown as values; std::vector, std::array and std::bitset (bit 0 first) as arrays;
std::map, multimap and unordered_map as key/value cards; std::set, multiset, unordered_set, list, forward_list and
deque as item cards; std::queue, stack and priority_queue through their underlying container; std::pair (first, second),
std::tuple ([0], [1], ...), std::optional (value, or has_value false) and std::variant (index, value) as small cards.
A pointer to a plain value inside an array (stack, heap, std::array, a struct's array field) is recorded as the array plus
the cell, so its arrow ends on that cell. std::unique_ptr, shared_ptr and weak_ptr are drawn as the pointer they manage (an arrow to the object). A pointer to a
polymorphic base class is followed as the object's real type, so it leads to the same box as the object.
Read from libstdc++'s layout and pretty printers on x86-64. Other library types are opaque ("contents not captured").
Limits: 32 frames, 300 heap nodes, 40 items per node, 40 locals.
Structs the C or C++ library keeps to itself are drawn as closed boxes ("contents not captured"), not field by field: a
name reserved for the implementation (`_IO_FILE` behind `FILE*`) that the user's file does not define, a type defined
only in another file's debug information, and a type that is declared but never defined. The user's own structs stay
open, even with such names (`typedef struct _Node {...} Node;`), and so do public library structs such as `struct tm`.
So a program draws the same whether or not the C library's debug symbols are installed (Ubuntu 24.04 installs them
with gdb; before, a FILE* opened into a dozen internal structs there).

## Crash containment (reliability protection, NOT a security sandbox)
Process groups, CPU/file-size/core rlimits, 6 GiB address-space cap on the tracer tree, kill on timeout, output-size
watcher, no-progress watcher (SIGINT after about 1.5 s on one line), trace-event cap, schema-checked reader for
tracer output. The program runs as your OS user: it can read your files and use the network (except what the scanner
rejects heuristically). Run only programs you trust.
Tested: user-program crash, infinite loop (single and multi-line), oversized output, memory hog, stack overflow,
malformed or flooding tracer output, hung tracer, missing toolchain, and a normal run afterwards each time.
Residual risks: a program that forks past the scanner, writes large files within rlimits, or sleeps in a syscall;
the scanner is text matching and can be bypassed.

## Trace format additions (additive, need owner OK)
Optional top-level: `diagnostics[]`, `exit_code`, `compile_ms`, `trace_ms`. Optional node fields: `storage`, `address`,
`freed`, `element_type`. Node types `array` and `std::vector`. A `<globals>` pseudo-frame. Version stays 1.0; old
recordings still load (tested), new fields are validated when present (tested).
