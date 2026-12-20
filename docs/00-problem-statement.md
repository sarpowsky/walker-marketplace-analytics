# Problem Statement

## Context

The project analyses three tables from an on-demand dog-walking marketplace in
Istanbul spanning 26 months (January 2019 – February 2021):

| Table | What it contains | Rows |
|---|---|---|
| `walkers` | The walker roster: signup time, demographics, home district | 730 |
| `walks` | Completed walk services with timestamps, distance and district | 18,329 |
| `demands` | Bid-level log of walkers requesting open orders | 22,802 |

The extract is real-world marketplace activity rather than a clean analytical
table. Some fields are undocumented, several columns are encoded as strings,
the three tables cover different populations and time windows, and some labels
are ambiguous. The work therefore treats data auditing and explicit assumptions
as part of the analysis, not as a preliminary step.

## Objectives

The project answers five linked questions:

1. **Walker profile table.** Build a one-row-per-walker view of the roster with
   21 lifecycle, volume, recency, bidding and cadence metrics, reconciling it
   against the source tables.
2. **Walker cohort table.** Label every completed service from the walker's
   perspective — first service, retained, return from passive, return from lost —
   using consecutive-service gaps and a sticky return window, then pivot counts
   by month.
3. **Service-behaviour analysis.** Explore how matching, bidding outcomes,
   liquidity, geography, timing, service mix, walk quality and cohort labels
   interact, and test the mechanisms behind the patterns rather than only
   describing them.
4. **Walker segmentation.** Group walkers by their full behavioural profile
   using unsupervised clustering, choose `k` from several internal validity
   measures, validate the partition with stability and cross-algorithm checks,
   and turn the segments into actionable profiles.
5. **30-day passivity prediction.** Predict the probability that a walker becomes
   inactive in the 30 days after a cutoff date, with strict leakage control,
   baseline comparison, threshold analysis and documented limitations.

## Method principles

- Every cleaning rule, threshold and reference date has one definition in
  `src/walker_analytics/config.py` and is defended in `docs/01`.
- Notebooks are executable narratives; reusable logic lives in the package and
  is covered by unit tests.
- Quantitative claims trace to executed notebook cells, including negative
  results and caveats that weaken a preferred conclusion.
- Model validation controls for temporal leakage and reports what a model is
  actually worth relative to a simple rule.

## Data availability

The raw extracts are proprietary and contain personal information (including
account identifiers and approximate location coordinates), so they are not
included in this repository. The monthly aggregate cohort table is the only
derived table committed. To run the notebooks without the original data, use
the synthetic generator described in the README; it reproduces the schema and
several of the data traps but not the reported numbers.
