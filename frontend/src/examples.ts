// The recordings bundled with the viewer, in public/examples/<name>.trace.json. They open without the backend.
// make_examples.py (repository root) writes these files; tests/examples.test.ts checks that this list and the
// folder name the same recordings, so a new or removed example cannot be forgotten in one of the two places.
export const EXAMPLES = [
  '01_scalars', '02_loop', '03_recursion', '04_list_mutation', '05_alias', '06_shallow_copy', '07_cycle',
  '08_stdout_input', '09_exception', '10_timeout', '11_linked_list_build', '12_linked_list_insert',
  '13_empty_and_single', '14_array_mutation', '15_alias_list_nodes', '16_access_marks', '17_fibonacci_tree',
  'cpp_01_linked_list_swap', 'cpp_02_arrays_structs', 'cpp_03_recursion', 'cpp_04_binary_tree_insert',
  'cpp_05_crash_null_pointer', 'cpp_06_use_after_free', 'cpp_07_memory_leak', 'cpp_08_uncaught_exception',
  'cpp_09_string_and_vector', 'cpp_10_writes_a_file',
];

// UI step 3: the first screen offers a few one-click examples, each chosen to show one idea.
export const CARDS = [
  { file: '05_alias', label: 'Explore alias example', title: 'Two names, one list', what: 'Aliasing: two arrows into the same list.' },
  { file: '03_recursion', label: 'Explore recursion example', title: 'Recursion', what: 'Stacked frames for factorial, and the values coming back.' },
  { file: '17_fibonacci_tree', label: 'Explore recursion tree example', title: 'Recursion tree', what: 'Every call of fib(5) as a tree; the repeated calls stand out.' },
  { file: '12_linked_list_insert', label: 'Explore linked list example', title: 'Linked list insert', what: 'Re-pointing next to put a node in the middle.' },
  { file: '14_array_mutation', label: 'Explore list example', title: 'Lists change in place', what: 'append, insert and pop on a list two names share.' },
  { file: 'cpp_04_binary_tree_insert', label: 'Explore C++ tree example', title: 'C++ binary tree', what: 'Pointers left and right as keys are inserted.' },
  { file: 'cpp_06_use_after_free', label: 'Explore C++ memory example', title: 'C++ use after free', what: 'A dangling pointer, caught by the memory check.' },
];
