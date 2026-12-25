"""Deterministic synthetic instruction (SFT) dataset for KodraGPT (torch-free).

Template-based Python tasks (functions, strings, lists, dicts, files,
classes, error handling) rendered in one fixed chat format:

    ### Instruction:
    Write a Python function `fibonacci(n)` that ...

    ### Response:
    <one-line explanation>

    ```python
    def fibonacci(n):
        ...
    ```
    <|endoftext|>

Why synthetic templates: no licensing questions, fully deterministic for a
given seed, and every response is verified to compile (ast.parse) before it
is kept. Honest scale: this teaches a ~5M-param model the *shape* of
answering an instruction and reinforces common Python patterns. It does not
make it a reliable coding assistant, and template data can overfit — mix
with real instruction data later if the model grows.

Output layout matches datasets/download_corpus.py: files/*.md (bundled
examples), manifest.json (corpus_pipeline.build_manifest), train.txt,
val.txt — so `training.train --manifest ... --require-ready` works as-is.
The default count is sized so train text clears the readiness gate's
>=1M-token floor with the BPE tokenizer.
"""
import ast
import hashlib
import os
import random
from dataclasses import dataclass
from typing import Callable, Dict, List, Tuple

from datasets.corpus_pipeline import build_manifest, build_training_text, write_manifest

DEFAULT_COUNT = 12000
EXAMPLES_PER_FILE = 20
END_MARKER = "<|endoftext|>"

_PHRASINGS = (
    "Write a Python function {sig} whose job is to {task}.",
    "Create a Python function {sig} to {task}.",
    "Implement {sig} in Python. It should {task}.",
    "Show me Python code for {sig}: {task}.",
    "In Python, write {sig} so that it will {task}.",
    "Write Python code defining {sig} to {task}.",
)
_NAMES = ("", "_v2", "_fn", "_helper", "_impl", "_py", "_x", "_2", "_a", "_b")


@dataclass(frozen=True)
class InstructionExample:
    category: str
    instruction: str
    response: str  # explanation + fenced code block

    def render(self) -> str:
        return (f"### Instruction:\n{self.instruction}\n\n"
                f"### Response:\n{self.response}\n{END_MARKER}\n")


def _ex(rng, category, sig, task, explanation, code):
    instruction = rng.choice(_PHRASINGS).format(sig=f"`{sig}`", task=task)
    response = f"{explanation}\n\n```python\n{code.strip()}\n```"
    return InstructionExample(category, instruction, response)


def _n(rng, base):
    return base + rng.choice(_NAMES)


# --- Task families: each takes rng, returns one example -------------------
def _fib(rng):
    f = _n(rng, "fibonacci")
    style = rng.choice(("iterative", "recursive", "memoized"))
    if style == "recursive":
        code = f"def {f}(n):\n    if n < 2:\n        return n\n    return {f}(n - 1) + {f}(n - 2)"
    elif style == "memoized":
        code = (f"def {f}(n, cache=None):\n    if cache is None:\n        cache = {{}}\n"
                f"    if n < 2:\n        return n\n    if n not in cache:\n"
                f"        cache[n] = {f}(n - 1, cache) + {f}(n - 2, cache)\n    return cache[n]")
    else:
        code = (f"def {f}(n):\n    a, b = 0, 1\n    for _ in range(n):\n"
                f"        a, b = b, a + b\n    return a")
    return _ex(rng, "math", f"{f}(n)", f"return the n-th Fibonacci number using a {style} approach",
               f"Here is a {style} Fibonacci implementation:", code)


def _factorial(rng):
    f = _n(rng, "factorial")
    if rng.random() < 0.5:
        code = f"def {f}(n):\n    if n < 0:\n        raise ValueError('n must be non-negative')\n    if n < 2:\n        return 1\n    return n * {f}(n - 1)"
        style = "recursive"
    else:
        code = (f"def {f}(n):\n    result = 1\n    for i in range(2, n + 1):\n"
                f"        result *= i\n    return result")
        style = "iterative"
    return _ex(rng, "math", f"{f}(n)", f"return n factorial (n!) with a {style} implementation",
               "Factorial multiplies every integer from 2 up to n:", code)


def _is_prime(rng):
    f = _n(rng, "is_prime")
    code = (f"def {f}(n):\n    if n < 2:\n        return False\n"
            f"    i = 2\n    while i * i <= n:\n        if n % i == 0:\n"
            f"            return False\n        i += 1\n    return True")
    return _ex(rng, "math", f"{f}(n)", "return True if n is a prime number, else False",
               "Only divisors up to the square root of n need checking:", code)


def _primes_up_to(rng):
    f = _n(rng, "primes_up_to")
    code = (f"def {f}(limit):\n    sieve = [True] * (limit + 1)\n"
            f"    sieve[0:2] = [False, False]\n    for i in range(2, int(limit ** 0.5) + 1):\n"
            f"        if sieve[i]:\n            for j in range(i * i, limit + 1, i):\n"
            f"                sieve[j] = False\n"
            f"    return [i for i, ok in enumerate(sieve) if ok]")
    return _ex(rng, "math", f"{f}(limit)", "return a list of all prime numbers up to limit (Sieve of Eratosthenes)",
               "The sieve marks multiples of each prime as composite:", code)


def _gcd_lcm(rng):
    kind = rng.choice(("gcd", "lcm"))
    f = _n(rng, kind)
    if kind == "gcd":
        code = f"def {f}(a, b):\n    while b:\n        a, b = b, a % b\n    return abs(a)"
        task, why = "return the greatest common divisor of a and b", "Euclid's algorithm:"
    else:
        code = (f"def {f}(a, b):\n    if a == 0 or b == 0:\n        return 0\n"
                f"    x, y = a, b\n    while y:\n        x, y = y, x % y\n"
                f"    return abs(a * b) // x")
        task, why = "return the least common multiple of a and b", "LCM follows from the GCD:"
    return _ex(rng, "math", f"{f}(a, b)", task, why, code)


def _fizzbuzz(rng):
    f = _n(rng, "fizzbuzz")
    a, b = rng.choice(((3, 5), (2, 7), (3, 7), (5, 7)))
    code = (f"def {f}(n):\n    out = []\n    for i in range(1, n + 1):\n"
            f"        if i % {a * b} == 0:\n            out.append('FizzBuzz')\n"
            f"        elif i % {a} == 0:\n            out.append('Fizz')\n"
            f"        elif i % {b} == 0:\n            out.append('Buzz')\n"
            f"        else:\n            out.append(str(i))\n    return out")
    return _ex(rng, "math", f"{f}(n)",
               f"return FizzBuzz lines for 1..n (Fizz for multiples of {a}, Buzz for multiples of {b})",
               "Check the combined multiple first:", code)


def _leap_year(rng):
    f = _n(rng, "is_leap_year")
    code = f"def {f}(year):\n    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)"
    return _ex(rng, "math", f"{f}(year)", "return True if year is a leap year",
               "Leap years are divisible by 4, except centuries not divisible by 400:", code)


def _temp_convert(rng):
    to_f = rng.random() < 0.5
    f = _n(rng, "celsius_to_fahrenheit" if to_f else "fahrenheit_to_celsius")
    code = f"def {f}(t):\n    return t * 9 / 5 + 32" if to_f else f"def {f}(t):\n    return (t - 32) * 5 / 9"
    task = "convert a Celsius temperature to Fahrenheit" if to_f else "convert a Fahrenheit temperature to Celsius"
    return _ex(rng, "math", f"{f}(t)", task, "Apply the standard conversion formula:", code)


def _reverse_string(rng):
    f = _n(rng, "reverse_string")
    if rng.random() < 0.5:
        code, why = f"def {f}(s):\n    return s[::-1]", "Slicing with a negative step reverses the string:"
    else:
        code = (f"def {f}(s):\n    chars = []\n    for ch in s:\n"
                f"        chars.insert(0, ch)\n    return ''.join(chars)")
        why = "Build the result by prepending each character:"
    return _ex(rng, "strings", f"{f}(s)", "return the string s reversed", why, code)


def _palindrome(rng):
    f = _n(rng, "is_palindrome")
    code = (f"def {f}(s):\n    cleaned = ''.join(ch.lower() for ch in s if ch.isalnum())\n"
            f"    return cleaned == cleaned[::-1]")
    return _ex(rng, "strings", f"{f}(s)",
               "return True if s is a palindrome, ignoring case, spaces and punctuation",
               "Normalize the text first, then compare with its reverse:", code)


def _count_vowels(rng):
    f = _n(rng, "count_vowels")
    code = f"def {f}(s):\n    return sum(1 for ch in s.lower() if ch in 'aeiou')"
    return _ex(rng, "strings", f"{f}(s)", "count the vowels (a, e, i, o, u) in s",
               "Count characters that appear in the vowel set:", code)


def _word_frequency(rng):
    f = _n(rng, "word_frequency")
    code = (f"def {f}(text):\n    counts = {{}}\n    for word in text.lower().split():\n"
            f"        word = word.strip('.,!?;:')\n        counts[word] = counts.get(word, 0) + 1\n"
            f"    return counts")
    return _ex(rng, "strings", f"{f}(text)", "return a dict counting how often each word appears in text",
               "Split into words and tally them in a dict:", code)


def _anagram(rng):
    f = _n(rng, "are_anagrams")
    code = (f"def {f}(a, b):\n    clean = lambda s: sorted(ch for ch in s.lower() if ch.isalpha())\n"
            f"    return clean(a) == clean(b)")
    return _ex(rng, "strings", f"{f}(a, b)", "return True if a and b are anagrams of each other",
               "Anagrams have the same letters, so compare the sorted letters:", code)


def _caesar(rng):
    f = _n(rng, "caesar_shift")
    code = (f"def {f}(text, shift):\n    out = []\n    for ch in text:\n"
            f"        if ch.isalpha():\n            base = ord('A') if ch.isupper() else ord('a')\n"
            f"            out.append(chr((ord(ch) - base + shift) % 26 + base))\n"
            f"        else:\n            out.append(ch)\n    return ''.join(out)")
    return _ex(rng, "strings", f"{f}(text, shift)", "shift every letter in text by shift places (Caesar cipher), leaving other characters unchanged",
               "Wrap around the alphabet with modulo 26:", code)


def _first_unique(rng):
    f = _n(rng, "first_unique_char")
    code = (f"def {f}(s):\n    counts = {{}}\n    for ch in s:\n"
            f"        counts[ch] = counts.get(ch, 0) + 1\n"
            f"    for ch in s:\n        if counts[ch] == 1:\n            return ch\n    return None")
    return _ex(rng, "strings", f"{f}(s)", "return the first character in s that occurs exactly once, or None",
               "Count all characters, then scan again in order:", code)


def _title_words(rng):
    f = _n(rng, "capitalize_words")
    code = f"def {f}(s):\n    return ' '.join(word.capitalize() for word in s.split())"
    return _ex(rng, "strings", f"{f}(s)", "return s with the first letter of every word capitalized",
               "Capitalize each word and join them back:", code)


def _list_stats(rng):
    kind = rng.choice(("sum", "average", "maximum", "minimum", "range"))
    f = _n(rng, {"sum": "sum_list", "average": "average", "maximum": "find_max",
                 "minimum": "find_min", "range": "value_range"}[kind])
    bodies = {
        "sum": "    total = 0\n    for x in numbers:\n        total += x\n    return total",
        "average": "    if not numbers:\n        return 0.0\n    return sum(numbers) / len(numbers)",
        "maximum": "    best = numbers[0]\n    for x in numbers[1:]:\n        if x > best:\n            best = x\n    return best",
        "minimum": "    best = numbers[0]\n    for x in numbers[1:]:\n        if x < best:\n            best = x\n    return best",
        "range": "    return max(numbers) - min(numbers) if numbers else 0",
    }
    tasks = {"sum": "return the sum of all numbers in the list",
             "average": "return the average of the numbers, or 0.0 for an empty list",
             "maximum": "return the largest number in a non-empty list",
             "minimum": "return the smallest number in a non-empty list",
             "range": "return the difference between the largest and smallest numbers"}
    return _ex(rng, "lists", f"{f}(numbers)", tasks[kind],
               f"A straightforward {kind} over the list:", f"def {f}(numbers):\n{bodies[kind]}")


def _filter_map(rng):
    kind = rng.choice(("evens", "odds", "squares", "positives", "lengths"))
    f = _n(rng, {"evens": "filter_even", "odds": "filter_odd", "squares": "square_all",
                 "positives": "filter_positive", "lengths": "word_lengths"}[kind])
    expr = {"evens": "[x for x in items if x % 2 == 0]",
            "odds": "[x for x in items if x % 2 != 0]",
            "squares": "[x * x for x in items]",
            "positives": "[x for x in items if x > 0]",
            "lengths": "[len(x) for x in items]"}[kind]
    task = {"evens": "return only the even numbers from items",
            "odds": "return only the odd numbers from items",
            "squares": "return a list with every number in items squared",
            "positives": "return only the positive numbers from items",
            "lengths": "return the length of each string in items"}[kind]
    return _ex(rng, "lists", f"{f}(items)", task, "A list comprehension does this in one line:",
               f"def {f}(items):\n    return {expr}")


def _unique(rng):
    f = _n(rng, "unique_items")
    code = (f"def {f}(items):\n    seen = set()\n    out = []\n"
            f"    for x in items:\n        if x not in seen:\n"
            f"            seen.add(x)\n            out.append(x)\n    return out")
    return _ex(rng, "lists", f"{f}(items)", "remove duplicates from items while keeping the original order",
               "Track what has been seen with a set:", code)


def _flatten(rng):
    f = _n(rng, "flatten")
    code = (f"def {f}(nested):\n    out = []\n    for group in nested:\n"
            f"        out.extend(group)\n    return out")
    return _ex(rng, "lists", f"{f}(nested)", "flatten a list of lists into a single list",
               "Extend the result with each inner list:", code)


def _chunk(rng):
    f = _n(rng, "chunk_list")
    code = (f"def {f}(items, size):\n    return [items[i:i + size] "
            f"for i in range(0, len(items), size)]")
    return _ex(rng, "lists", f"{f}(items, size)", "split items into chunks of length size (the last chunk may be shorter)",
               "Slice at every multiple of size:", code)


def _binary_search(rng):
    f = _n(rng, "binary_search")
    code = (f"def {f}(items, target):\n    lo, hi = 0, len(items) - 1\n"
            f"    while lo <= hi:\n        mid = (lo + hi) // 2\n"
            f"        if items[mid] == target:\n            return mid\n"
            f"        if items[mid] < target:\n            lo = mid + 1\n"
            f"        else:\n            hi = mid - 1\n    return -1")
    return _ex(rng, "algorithms", f"{f}(items, target)",
               "return the index of target in the sorted list items using binary search, or -1",
               "Halve the search range each step:", code)


def _linear_search(rng):
    f = _n(rng, "find_index")
    code = (f"def {f}(items, target):\n    for i, x in enumerate(items):\n"
            f"        if x == target:\n            return i\n    return -1")
    return _ex(rng, "algorithms", f"{f}(items, target)",
               "return the index of the first occurrence of target in items, or -1",
               "Scan the list once with enumerate:", code)


def _bubble_sort(rng):
    f = _n(rng, "bubble_sort")
    code = (f"def {f}(items):\n    result = list(items)\n"
            f"    for end in range(len(result) - 1, 0, -1):\n"
            f"        for i in range(end):\n"
            f"            if result[i] > result[i + 1]:\n"
            f"                result[i], result[i + 1] = result[i + 1], result[i]\n"
            f"    return result")
    return _ex(rng, "algorithms", f"{f}(items)", "return a sorted copy of items using bubble sort",
               "Repeatedly swap neighbouring out-of-order items:", code)


def _two_sum(rng):
    f = _n(rng, "two_sum")
    code = (f"def {f}(numbers, target):\n    seen = {{}}\n"
            f"    for i, x in enumerate(numbers):\n"
            f"        if target - x in seen:\n            return (seen[target - x], i)\n"
            f"        seen[x] = i\n    return None")
    return _ex(rng, "algorithms", f"{f}(numbers, target)",
               "return indices of two numbers that add up to target, or None",
               "Remember values seen so far in a dict:", code)


def _transpose(rng):
    f = _n(rng, "transpose")
    code = f"def {f}(matrix):\n    return [list(row) for row in zip(*matrix)]"
    return _ex(rng, "lists", f"{f}(matrix)", "transpose a matrix (rows become columns)",
               "zip with unpacking pairs up the columns:", code)


def _dict_ops(rng):
    kind = rng.choice(("merge", "invert", "sort_by_value", "filter_values", "zip_dict"))
    if kind == "merge":
        f = _n(rng, "merge_dicts")
        code = f"def {f}(a, b):\n    result = dict(a)\n    result.update(b)\n    return result"
        return _ex(rng, "dicts", f"{f}(a, b)", "merge two dicts into a new dict, with b winning on shared keys",
                   "Copy the first dict, then update it with the second:", code)
    if kind == "invert":
        f = _n(rng, "invert_dict")
        code = f"def {f}(d):\n    return {{value: key for key, value in d.items()}}"
        return _ex(rng, "dicts", f"{f}(d)", "return a new dict with keys and values swapped",
                   "A dict comprehension swaps each pair:", code)
    if kind == "sort_by_value":
        f = _n(rng, "sort_by_value")
        code = f"def {f}(d):\n    return sorted(d.items(), key=lambda item: item[1])"
        return _ex(rng, "dicts", f"{f}(d)", "return the (key, value) pairs of d sorted by value",
                   "Sort the items using the value as the key:", code)
    if kind == "filter_values":
        threshold = rng.choice((0, 10, 50, 100))
        f = _n(rng, "filter_dict")
        code = f"def {f}(d):\n    return {{k: v for k, v in d.items() if v > {threshold}}}"
        return _ex(rng, "dicts", f"{f}(d)", f"keep only entries of d whose value is greater than {threshold}",
                   "Filter with a dict comprehension:", code)
    f = _n(rng, "make_dict")
    code = f"def {f}(keys, values):\n    return dict(zip(keys, values))"
    return _ex(rng, "dicts", f"{f}(keys, values)", "build a dict pairing each key with the matching value",
               "zip pairs the two lists up:", code)


def _file_io(rng):
    kind = rng.choice(("read_lines", "count_lines", "write_text", "read_json", "write_json", "append_line"))
    if kind == "read_lines":
        f = _n(rng, "read_lines")
        code = (f"def {f}(path):\n    with open(path, encoding='utf-8') as fh:\n"
                f"        return [line.rstrip('\\n') for line in fh]")
        task, why = "read a text file and return its lines without trailing newlines", "A with-block closes the file automatically:"
    elif kind == "count_lines":
        f = _n(rng, "count_lines")
        code = (f"def {f}(path):\n    count = 0\n    with open(path, encoding='utf-8') as fh:\n"
                f"        for _ in fh:\n            count += 1\n    return count")
        task, why = "count the number of lines in a text file", "Iterate the file object line by line:"
    elif kind == "write_text":
        f = _n(rng, "write_text")
        code = (f"def {f}(path, text):\n    with open(path, 'w', encoding='utf-8') as fh:\n"
                f"        fh.write(text)")
        task, why = "write text to the file at path, replacing any existing content", "Open in write mode inside a with-block:"
    elif kind == "append_line":
        f = _n(rng, "append_line")
        code = (f"def {f}(path, line):\n    with open(path, 'a', encoding='utf-8') as fh:\n"
                f"        fh.write(line + '\\n')")
        task, why = "append one line to the file at path", "Append mode adds to the end of the file:"
    elif kind == "read_json":
        f = _n(rng, "load_json")
        code = (f"import json\n\n\ndef {f}(path):\n    with open(path, encoding='utf-8') as fh:\n"
                f"        return json.load(fh)")
        task, why = "load and return the JSON data stored in the file at path", "json.load parses the file object:"
    else:
        f = _n(rng, "save_json")
        code = (f"import json\n\n\ndef {f}(path, data):\n    with open(path, 'w', encoding='utf-8') as fh:\n"
                f"        json.dump(data, fh, indent=2)")
        task, why = "save data as JSON to the file at path", "json.dump writes the data with indentation:"
    return _ex(rng, "files", f"{f}(path)" if kind in ("read_lines", "count_lines") else f"{f}(path, ...)",
               task, why, code)


def _classes(rng):
    kind = rng.choice(("stack", "queue", "bank", "rectangle", "counter", "point"))
    if kind == "stack":
        cls = rng.choice(("Stack", "SimpleStack", "MyStack"))
        code = (f"class {cls}:\n    def __init__(self):\n        self._items = []\n\n"
                f"    def push(self, item):\n        self._items.append(item)\n\n"
                f"    def pop(self):\n        return self._items.pop()\n\n"
                f"    def peek(self):\n        return self._items[-1] if self._items else None\n\n"
                f"    def is_empty(self):\n        return not self._items")
        task, why = "a stack class with push, pop, peek and is_empty methods", "A list works well as the backing store:"
        sig = cls
    elif kind == "queue":
        cls = rng.choice(("Queue", "SimpleQueue", "MyQueue"))
        code = (f"from collections import deque\n\n\nclass {cls}:\n"
                f"    def __init__(self):\n        self._items = deque()\n\n"
                f"    def enqueue(self, item):\n        self._items.append(item)\n\n"
                f"    def dequeue(self):\n        return self._items.popleft()\n\n"
                f"    def is_empty(self):\n        return not self._items")
        task, why = "a queue class with enqueue, dequeue and is_empty methods", "collections.deque gives fast pops from the left:"
        sig = cls
    elif kind == "bank":
        cls = rng.choice(("BankAccount", "Account", "Wallet"))
        code = (f"class {cls}:\n    def __init__(self, owner, balance=0):\n"
                f"        self.owner = owner\n        self.balance = balance\n\n"
                f"    def deposit(self, amount):\n        if amount <= 0:\n"
                f"            raise ValueError('amount must be positive')\n"
                f"        self.balance += amount\n        return self.balance\n\n"
                f"    def withdraw(self, amount):\n        if amount > self.balance:\n"
                f"            raise ValueError('insufficient funds')\n"
                f"        self.balance -= amount\n        return self.balance")
        task, why = "a bank account class with deposit and withdraw that rejects invalid amounts", "Validate amounts before changing the balance:"
        sig = cls
    elif kind == "rectangle":
        cls = rng.choice(("Rectangle", "Rect", "Box"))
        code = (f"class {cls}:\n    def __init__(self, width, height):\n"
                f"        self.width = width\n        self.height = height\n\n"
                f"    def area(self):\n        return self.width * self.height\n\n"
                f"    def perimeter(self):\n        return 2 * (self.width + self.height)")
        task, why = "a rectangle class with area and perimeter methods", "Store the sides, compute from them:"
        sig = cls
    elif kind == "counter":
        cls = rng.choice(("Counter", "ClickCounter", "Tally"))
        code = (f"class {cls}:\n    def __init__(self):\n        self.value = 0\n\n"
                f"    def increment(self, by=1):\n        self.value += by\n        return self.value\n\n"
                f"    def reset(self):\n        self.value = 0")
        task, why = "a counter class with increment and reset methods", "Keep the count in an instance attribute:"
        sig = cls
    else:
        cls = rng.choice(("Point", "Point2D", "Vec2"))
        code = (f"import math\n\n\nclass {cls}:\n    def __init__(self, x, y):\n"
                f"        self.x = x\n        self.y = y\n\n"
                f"    def distance_to(self, other):\n"
                f"        return math.hypot(self.x - other.x, self.y - other.y)\n\n"
                f"    def __repr__(self):\n        return f'{cls}({{self.x}}, {{self.y}})'")
        task, why = "a 2D point class with a distance_to method", "math.hypot computes the Euclidean distance:"
        sig = cls
    instruction = rng.choice((
        f"Write a Python class `{sig}`: {task}.",
        f"Create {task} in Python, named `{sig}`.",
        f"Implement {task} as a Python class called `{sig}`.",
    ))
    return InstructionExample("classes", instruction,
                              f"{why}\n\n```python\n{code}\n```")


def _errors(rng):
    kind = rng.choice(("safe_divide", "parse_int", "get_or_default", "validate_age"))
    if kind == "safe_divide":
        f = _n(rng, "safe_divide")
        code = (f"def {f}(a, b):\n    try:\n        return a / b\n"
                f"    except ZeroDivisionError:\n        return None")
        task, why = "divide a by b, returning None instead of raising on division by zero", "Catch the specific exception:"
    elif kind == "parse_int":
        f = _n(rng, "parse_int")
        code = (f"def {f}(text, default=0):\n    try:\n        return int(text)\n"
                f"    except (TypeError, ValueError):\n        return default")
        task, why = "convert text to an int, returning a default value if it is not a valid number", "int() raises ValueError on bad input:"
    elif kind == "get_or_default":
        f = _n(rng, "get_or_default")
        code = (f"def {f}(d, key, default=None):\n    try:\n        return d[key]\n"
                f"    except KeyError:\n        return default")
        task, why = "look up key in dict d, returning a default instead of raising KeyError", "Handle the missing-key case explicitly:"
    else:
        f = _n(rng, "validate_age")
        code = (f"def {f}(age):\n    if not isinstance(age, int):\n"
                f"        raise TypeError('age must be an int')\n"
                f"    if age < 0 or age > 150:\n        raise ValueError('age out of range')\n"
                f"    return age")
        task, why = "validate an age value, raising TypeError or ValueError for invalid input", "Check type first, then range:"
    return _ex(rng, "errors", f"{f}(...)", task, why, code)


def _explain(rng):
    topic, answer = rng.choice((
        ("a list and a tuple",
         "A list is mutable (you can append, remove and change items), while a tuple is "
         "immutable once created. Use a list for collections that change, and a tuple for "
         "fixed records such as coordinates. Tuples can also be dict keys; lists cannot."),
        ("`==` and `is`",
         "`==` compares values for equality, while `is` checks that two names refer to the "
         "exact same object. Use `==` for values and `is` mainly for `None` checks."),
        ("a for loop and a while loop",
         "A for loop iterates over a known sequence, while a while loop repeats until a "
         "condition becomes false. Prefer for when you know what you are iterating over."),
        ("a dict and a set",
         "A dict maps keys to values; a set stores unique values with no mapping. Both use "
         "hashing, so membership tests are fast in each."),
        ("mutable default arguments",
         "Default argument values are created once, so a mutable default like `def f(x=[])` "
         "is shared between calls and keeps state. Use `None` as the default and create the "
         "list inside the function instead."),
    ))
    instruction = rng.choice((
        f"Explain the difference between {topic} in Python.",
        f"In Python, what is the difference between {topic}?",
        f"Explain {topic} for a Python beginner.",
    ))
    return InstructionExample("explain", instruction, answer)


_FAMILIES: Tuple[Callable[[random.Random], InstructionExample], ...] = (
    _fib, _factorial, _is_prime, _primes_up_to, _gcd_lcm, _fizzbuzz,
    _leap_year, _temp_convert, _reverse_string, _palindrome, _count_vowels,
    _word_frequency, _anagram, _caesar, _first_unique, _title_words,
    _list_stats, _filter_map, _unique, _flatten, _chunk, _binary_search,
    _linear_search, _bubble_sort, _two_sum, _transpose, _dict_ops,
    _file_io, _classes, _errors, _explain,
)


_EXTRA_REQUIREMENTS = (
    "Keep the solution simple and readable.",
    "Use only the Python standard library.",
    "Do not print anything; just return the result.",
    "Make it work for typical inputs.",
    "Write clean, beginner-friendly code.",
    "Avoid unnecessary complexity.",
    "Use clear variable names.",
    "Keep it short.",
    "Handle the common cases correctly.",
    "No external packages, please.",
    "Make the code easy to follow.",
    "Prefer a straightforward approach.",
)


def _augment(rng, ex):
    """Append 0-2 neutral requirement sentences. Widens the unique-example
    space and teaches the model to ignore harmless extra wording."""
    extras = rng.sample(_EXTRA_REQUIREMENTS, rng.choice((0, 1, 1, 2)))
    if not extras:
        return ex
    return InstructionExample(ex.category,
                              ex.instruction + " " + " ".join(extras),
                              ex.response)


def _code_compiles(response: str) -> bool:
    if "```python" not in response:
        return True  # explanation-only answer
    code = response.split("```python", 1)[1].split("```", 1)[0]
    try:
        ast.parse(code)
        return True
    except SyntaxError:
        return False


def generate_examples(count: int = DEFAULT_COUNT, seed: int = 42) -> List[InstructionExample]:
    """Deterministically generate `count` unique, compile-checked examples."""
    if count <= 0:
        raise ValueError("count must be positive")
    rng = random.Random(seed)
    examples: List[InstructionExample] = []
    seen = set()
    attempts = 0
    while len(examples) < count:
        attempts += 1
        if attempts > count * 50:
            raise RuntimeError("could not generate enough unique examples; lower count")
        ex = _augment(rng, rng.choice(_FAMILIES)(rng))
        digest = hashlib.sha256(ex.render().encode("utf-8")).hexdigest()
        if digest in seen or not _code_compiles(ex.response):
            continue
        seen.add(digest)
        examples.append(ex)
    rng.shuffle(examples)
    return examples


def write_instruction_dataset(output_dir: str, count: int = DEFAULT_COUNT,
                              seed: int = 42, val_ratio: float = 0.05) -> Dict:
    """Write files/*.md + manifest.json + train.txt + val.txt under
    output_dir, in the same layout as the corpus downloader."""
    examples = generate_examples(count=count, seed=seed)
    files_dir = os.path.join(output_dir, "files")
    os.makedirs(files_dir, exist_ok=True)
    for start in range(0, len(examples), EXAMPLES_PER_FILE):
        bundle = examples[start:start + EXAMPLES_PER_FILE]
        path = os.path.join(files_dir, f"instructions_{start // EXAMPLES_PER_FILE:05d}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(ex.render() for ex in bundle))
    manifest = build_manifest(
        files_dir, seed=seed, val_ratio=val_ratio, test_ratio=0.0,
        license="synthetic-template (original)",
        source="kodra-synthetic-instructions",
    )
    if manifest.split_counts.get("val", 0) == 0 or manifest.split_counts.get("train", 0) == 0:
        raise RuntimeError("split produced an empty train/val set; increase count")
    manifest_path = os.path.join(output_dir, "manifest.json")
    write_manifest(manifest, manifest_path)
    sizes = {}
    for split_name in ("train", "val"):
        text = build_training_text(manifest, split=split_name)
        sizes[split_name] = len(text)
        with open(os.path.join(output_dir, f"{split_name}.txt"), "w", encoding="utf-8") as f:
            f.write(text)
    categories: Dict[str, int] = {}
    for ex in examples:
        categories[ex.category] = categories.get(ex.category, 0) + 1
    return {
        "examples": len(examples),
        "categories": categories,
        "train_chars": sizes["train"],
        "val_chars": sizes["val"],
        "manifest": manifest_path,
        "output_dir": output_dir,
    }
