# Tailroom on a blank page

Set a 35-minute timer. Close the repository and disable code completion. Record a two-minute design explanation first. Use only these signatures and write your answers in a new local file called my_solution.py.

1. Implement `top(scores, seen, k)`. Return at most k unseen indices by descending score. Lower IDs win ties. Handle negative scores and an empty candidate set. Give the sort complexity and propose a bounded heap alternative.
2. Implement `batch(arrivals, cap, wait)`. Times are sorted integers, cap is positive, wait is nonnegative. The first request starts the clock. Return (dispatch time, count) for the first batch. Dispatch on capacity or deadline, including arrivals exactly at the deadline. Explain why a real event loop might dispatch later.
3. Implement `switch(deltas, misses, margin)`. Positive latency differences favor adaptive. At least two thirds must be strictly positive and reach the inclusive margin. Sum of changes in late request counts must be nonpositive. Return a Boolean for one workload. Explain why the rule is insufficient for launch.

Run `python scripts/skills_check.py my_solution.py`. Only after your first attempt, compare with `python scripts/skills_check.py --reference`. Add a case the reference doesn't check. Repeat tomorrow from a blank file.

## Follow-up questions

- Sketch the HTTP queue. Where can a client disappear? Why can an expired thread still consume CPU? How would you isolate a stuck worker?
- Explain why 100,436 prebatched lists/s does not predict HTTP capacity. Identify which clocks include network, waiting and rejection.
- Give the storage complexity of EASE and a two-tower model. When could the less accurate model be worth the tradeoff?
- Explain how repeated baskets, replayed arrival schedules and alternate training runs affect confidence. Design a prospective test with a new time window.
- Choose one graph, reconstruct its denominator from the JSON, and explain how a misleading result could survive every existing test.

A credible interview answer includes your own reasoning, a failure you reproduced and what you changed. Describe use of coding assistance accurately. Passing the examples alone does not establish authorship or competence.
