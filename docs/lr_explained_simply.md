# The LR Wrapper, Explained Simply

## What OpenROAD Does Today

Imagine you're a teacher grading 500 exam papers. Your goal: get every student to a passing score (slack ≥ 0).

OpenROAD's current approach:

1. **Stack all the papers worst-to-best** (sort endpoints by slack)
2. **Pick up the worst paper** (endpoint #1)
3. **Tutor that student intensely** — try different teaching methods (VT swap, sizing, buffering) one at a time, up to 500 sessions per student
4. **After each session, check**: did the student improve? If yes, keep going. If 50 sessions in a row make them *worse*, give up on this student and move to the next paper.
5. **Never re-sort the stack.** Even though tutoring student #1 may have accidentally taught (or confused) students #2-#50 who share the same classroom (paths share gates), you don't check — you just proceed to the next paper in the original order.
6. **You only care about the single worst student** (WNS). A tutoring session that helps the worst student by 0.001 points but fails 20 other students is considered "good."

### Why this is slow

- You spend 500 sessions on student #1, but students #2–#10 who sit in the same classroom already got better (or worse) as a side effect. You don't know until you reach their paper.
- Student #200 in your stack might now be the actual worst student, but you won't reach them for another 200 papers.
- You throw away a lot of work: "tried 50 things, none helped, undo everything."

---

## What the LR Wrapper Does Differently

The LR wrapper is like a **smarter teaching strategy**. Instead of one marathon tutoring session, it works in **short rounds** with a key trick: **raising the bar**.

### The "Raising the Bar" Trick

Here's the core idea:

> Instead of saying "you pass at 70 points," temporarily tell students "you pass at 75 points."

This is what `-setup_margin` does. When you set it to 0.05 ns, you're telling OpenROAD:
> "Treat any path with less than 0.05 ns of slack as failing — even if it technically passes."

**Why would you deliberately make the test harder?**

Because it forces the optimizer to **over-fix** the worst paths. When you over-fix the worst paths, the improvements naturally spill over to nearby paths (because they share gates). This spill-over effect is exactly what's missing from the greedy approach.

Think of it like a thermostat:
- Set it to exactly 70°F → the room hovers between 68–72°F, sometimes dipping too cold
- Set it to 73°F → the room stays solidly above 70°F because the heater works a bit harder than strictly necessary

The margin λ is your thermostat setting. You set it a few degrees above what you actually need.

---

### The Full Strategy in Plain English

```
Round 1:  "The bar is at 72 points. Fix only the 5 worst students."
          → Fast. Big improvements on the worst cases.

Round 2:  "The bar is at 73 points. Fix the worst 20%."
          → Re-sort the papers first! Some students got better/worse
            from Round 1's side effects.

Round 3:  "The bar is at 71 points. Fix the worst 50%."
          → We made good progress, so we LOWER the bar a bit.
            This is important — if we keep the bar too high,
            we'll over-tutor and waste effort (like over-sizing gates
            wastes power and area).

Round 4:  "The bar is at 70.5 points. Fix the worst 80%."
          → Nearly done. Fine-tuning.

Final:    "The bar is at 70 points (the real target). Fix everyone."
          → Clean up any remaining failures.
```

### Three key differences from OpenROAD's approach

**1. Re-sort between rounds**

After each round, we look at the papers again with fresh eyes. Students who got fixed as a side effect are skipped. Students who got worse get promoted to the top of the stack. This avoids the "stale ordering" problem.

**2. Adjust the bar dynamically**

- Making good progress? → Lower the bar (save effort for where it matters)
- Stalling? → Raise the bar (push harder)
- Stalling repeatedly? → Lower *how much* we raise/lower (we're probably oscillating)

This is the "adaptive step" logic. In code:

```tcl
if {progress is good} {
    set bar [expr {$bar * 0.7}]     ;# relax — save power
} elseif {stalling} {
    set bar [expr {$bar * 1.5}]     ;# push harder
} elseif {stalling again} {
    set step [expr {$step * 0.5}]   ;# we're overshooting, calm down
}
```

**3. Use different tools at different stages**

- Early rounds: only use fast, cheap tools (resizing, VT swap — like giving students a quick tip)
- Later rounds: bring in expensive tools (buffering, cloning — like restructuring the entire lesson plan)

This avoids spending expensive effort when cheap fixes would do.

---

## A Concrete Example

Say you have 1000 paths with timing violations. The worst has -0.5 ns slack.

### OpenROAD's approach (single call):

```
Iteration    1: Fix path #1 (slack -0.5ns). Try 87 moves. Slack → -0.2ns.
Iteration   88: Fix path #1 still. Try 43 more. Slack → -0.05ns.
Iteration  131: Fix path #1 still. Try 50 moves that make it worse. Roll back.
Iteration  181: Move to path #2 (slack -0.4ns at start... but now it's -0.1ns
                because fixing path #1 helped it).
                Still process it though, because the list wasn't re-sorted.
...
Iteration  800: Path #500 in original order. Its slack was -0.01ns at start,
                but it's now -0.3ns because earlier fixes hurt it.
                Nobody knew until now.
...
Iteration 1500: Hit iteration limit. Done. Total useful iterations: ~400.
                Wasted iterations: ~1100.
```

### LR wrapper approach:

```
Round 0 (λ=0.02, fix worst 5%):
  repair_timing sees 1000 violations, processes worst 50.
  ~200 iterations. TNS improves by 40%.
  Side effect: 150 other paths also fixed.

Round 1 (λ=0.03, fix worst 20%):
  Re-sort! Now only 650 violations remain. Process worst 130.
  ~200 iterations. TNS improves by 25% more.

Round 2 (λ=0.02, fix worst 50%):  ← λ reduced, good progress
  Re-sort! Only 300 violations remain. Process worst 150.
  ~150 iterations. TNS improves by 20%.

Round 3 (λ=0.01, fix worst 80%):
  Re-sort! Only 80 violations remain. Process worst 64.
  ~100 iterations. Almost done.

Final (λ=0, fix 100%):
  ~50 iterations. Clean up 12 remaining violations.

Total: ~700 iterations. Wasted: ~50.
```

---

## Why "Lagrangian"?

The name comes from a mathematical technique where you handle constraints (like "slack must be ≥ 0") by converting them into penalties in the objective. Instead of saying "you MUST pass," you say "every point below passing costs you a penalty." The penalty multiplier (λ) gets adjusted iteratively until the constraints are satisfied.

In our case:
- **Constraint**: every path must have slack ≥ 0
- **Penalty**: we raise the passing bar (margin) — paths that are *almost* passing still get penalized
- **Adjustment**: we raise/lower the bar based on how well we're doing

That's really all there is to it. The math is just a formal way of saying: **set the bar higher than you need, adjust as you go, and re-evaluate frequently.**
