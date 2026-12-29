"""Offline interview practice. Run with --reference or supply your own Python file."""
from pathlib import Path
import runpy
import sys


def top(scores, seen, k):
    candidates = [i for i in range(len(scores)) if i not in seen]
    return sorted(candidates, key=lambda i: (-scores[i], i))[:k]


def batch(arrivals, cap, wait):
    deadline = arrivals[0] + wait
    selected = [t for t in arrivals[:cap] if t <= deadline]
    return (selected[-1] if len(selected) == cap else deadline, len(selected))


def switch(deltas, misses, margin):
    wins = sum(d > 0 and d >= margin for d in deltas)
    return 3*wins >= 2*len(deltas) and sum(misses) <= 0


def check(answers):
    rank = answers["top"]
    group = answers["batch"]
    decide = answers["switch"]
    assert rank([1, 1, 4, 3], [2], 2) == [3, 0]
    assert rank([-4, -5], [0], 10) == [1]
    assert rank([1], [0], 2) == []
    assert group([5, 7, 9], 2, 3) == (7, 2)
    assert group([0, 2, 9], 4, 2) == (2, 2)
    assert group([2, 2, 2], 2, 0) == (2, 2)
    assert group([4], 1, 9) == (4, 1)
    assert decide([1, 2, -5], [0, 0, 0], 1)
    assert not decide([0, 1, 0], [0, 0, 0], 0)
    assert not decide([2, 3, 4], [1, -1, 1], 1)
    assert not decide([1, 1, 0, 0], [0]*4, 1)
    print("11 examples passed. Explain one failure mode per function.")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit("Use python scripts/skills_check.py --reference or your_solution.py")
    check(globals() if sys.argv[1] == "--reference" else runpy.run_path(str(Path(sys.argv[1]))))
