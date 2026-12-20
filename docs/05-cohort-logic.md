# Cohort Logic

Implementation: [`src/walker_analytics/cohort.py`](../src/walker_analytics/cohort.py).
Tests: [`tests/test_cohort.py`](../tests/test_cohort.py) — 21 cases.

## The rules

Every completed walk service gets exactly one label, from the **walker's**
perspective.

| Label | Condition |
|---|---|
| **First Service** | The walker's first service, plus everything within 30 days of it |
| **Return From Lost** | Gap since previous service ≥ 60 days. **Sticky for 30 days** |
| **Return From Passive** | Gap since previous service 30–60 days. **Sticky for 30 days** |
| **Retained** | Gap under 30 days, and none of the above applies |

Precedence: First Service wins outright inside its window. Then a fresh return
event. Then an inherited sticky label. Then Retained.

## Why this cannot be vectorised

The two return labels are **sticky**: *"After the first 'Return From Loss' labeled
service, all the services in 1 month should also be labeled as 'Return From Loss'
for this specific walker."*

A service's label therefore depends on a label assigned to an **earlier service**,
not on any property of the service itself. Consider:

```
2020-01-01   first service
2020-05-01   gap 121 days  ->  Return From Lost
2020-05-04   gap   3 days  ->  Return From Lost   (inherited)
```

A `groupby().diff()` on gaps would tag the third service `Retained`, because its
own gap is 3 days. Only a sequential replay carries the state forward. Each
walker's services are therefore sorted and walked in order.

## Worked example

The full set of transitions, reproduced in notebook 03:

| # | Date | Gap | Label | Why |
|---|---|---|---|---|
| 1 | 2020-01-01 | — | First Service | first ever |
| 2 | 2020-01-20 | 19 | First Service | within 30d of first |
| 3 | 2020-02-15 | 26 | Retained | gap < 30 |
| 4 | 2020-04-05 | 50 | Return From Passive | 30 ≤ gap < 60 |
| 5 | 2020-04-12 | 7 | Return From Passive | **inherited** — sticky window |
| 6 | 2020-05-20 | 38 | Return From Passive | fresh passive event |
| 7 | 2020-09-01 | 104 | Return From Lost | gap ≥ 60 |
| 8 | 2020-09-10 | 9 | Return From Lost | **inherited** |
| 9 | 2020-10-25 | 45 | Return From Passive | fresh event overrides old sticky state |
| 10 | 2020-11-01 | 7 | Return From Passive | **inherited** |

Rows 5, 8 and 10 are the ones a naive gap comparison gets wrong.

## Boundary conventions

The rules describe gaps of more than 60 days and 30–60 days, which leaves the
exact edges open. Applied consistently and pinned by tests:

| Gap | Label |
|---|---|
| < 30 days | Retained |
| exactly 30 | Return From Passive |
| 30–59 | Return From Passive |
| exactly 60 | Return From Lost |
| > 60 | Return From Lost |

The First-Service window is **inclusive of day 30**: a service exactly 30 days
after the first is still First Service; day 31 exits the window.

One consequence worth stating: a walker whose second ever service falls 31 days
after their first is labelled **Return From Passive**, not Retained — the gap is
judged on its own once the First window closes. This follows from the rules as
written.

## The ambiguity in `Retained`

The problem statement defines `Retained` as a service completed within 30 days
that is not labelled as another tag above.

Read literally, "completed a service in 30 days" is **forward-looking** — it would
make a service's label depend on the future, and would leave every walker's final
service unlabelled.

**Interpretation used:** a backward-looking gap of under 30 days from the previous
service.

**Why:** it makes the four labels a genuine partition of every service. This is
asserted in notebook 03 (`pivot total == walks`, 18,329 = 18,329) and covered by
`TestPartition` in the test suite.

## Sticky window mechanics

- The window is measured **from the returning service**, not from the calendar
  month boundary — matching the one-month stickiness rule.
- A **new** return event overrides and restarts the window, whichever direction it
  goes (a Lost can follow a Passive, and vice versa).
- Once expired, labelling falls back to Retained.

Test coverage for exactly these cases:

| Test | Pins |
|---|---|
| `test_short_gap_after_a_return_inherits_the_label` | the core stickiness rule |
| `test_stickiness_expires_after_30_days` | the window has an end |
| `test_a_new_return_restarts_the_sticky_window` | fresh events override |
| `test_lost_then_passive_downgrade` | a return can downgrade, not just escalate |
| `test_unsorted_input_is_handled` | source row order cannot change any label |

## Scope

The cohort table covers **all 18,329 walks by all 1,129 walkers**, not just the
730-walker roster used by the Walker Basic Info Table.

The unit of analysis is the **service**, and no label needs `signuptime` — every
one derives from gaps between consecutive walks. Restricting to the 355 roster
walkers with walks would discard 63% of services for no gain.

This is a deliberate scope difference from the Walker Basic Info Table, stated at the top of
notebook 03.

## Caveats on reading the output

1. **Left-censoring.** Data starts 2019-01-03, so every walker already active
   before then appears as a First Service in January 2019. That month's 141
   first-services are an artefact of where the extract begins.
2. **Right-censoring.** February 2021 is partial (to the 26th), so its counts are
   not comparable to a full month.
3. **`checkintime` is a scheduled time**, not an observed one. It is still the
   correct ordering key, but a handful of labels near month boundaries would move
   if actual start times were available.

## What the table shows

| Label | Services | Share |
|---|---|---|
| Retained | 10,359 | 56.5% |
| First Service | 5,915 | 32.3% |
| Return From Lost | 1,178 | 6.4% |
| Return From Passive | 877 | 4.8% |

**32% of every service ever delivered came from a walker in their first 30 days.**
For a marketplace that is a warning: a third of delivered supply comes from people
who just arrived, so the platform must keep recruiting to stand still.

The COVID-19 signature is the clearest pattern in the whole dataset:

| Month | First Service | Retained | Return From Lost |
|---|---|---|---|
| 2020-02 | 435 | 612 | 41 |
| 2020-04 | 58 | 378 | 12 |
| **2020-05** | **8** | 333 | 21 |
| **2020-06** | 65 | 492 | **144** |

New-walker acquisition fell 98% and effectively stopped, while the existing base
kept working. As restrictions eased, reactivation spiked to its highest value in
the entire series.
