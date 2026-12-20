# Development Workflow

How the repository is organised and the conventions used while building it.

## Commit conventions

**Subject line** — imperative mood, under ~70 characters, describing the change
rather than the file touched:

```
Add core pipeline: cleaning, Walker Basic Info Table, cohort labelling
```

**Body** — why, not what. The diff already shows what changed; the body explains
the decision behind it:

```
- cohort.py labels every service via an explicit per-walker state machine,
  because the two return labels are sticky and cannot be vectorised.
```

**Commit granularity** — one logical unit per commit, so each one runs. Notebooks
are committed after a clean restart-and-run-all, never with stale or
out-of-order execution counts.

## Tests and continuous integration

The reusable analysis logic lives in `src/walker_analytics/` and is covered by
91 unit tests in `tests/`:

```bash
pytest tests/ -v
```

The CI workflow runs the same suite on Python 3.12, plus a smoke pass of the
full cleaning and table-building pipeline on generated synthetic data so the
pipeline stays runnable without the proprietary extracts. Unit tests pin the
cohort boundary rules, Turkish place folding, rating-tuple parsing, bid-outcome
logic, segmentation checks and both leakage tests. The synthetic smoke pass is a
shape/invariant check, not a numerical reproduction of the reported results.

## Notebooks in version control

Notebooks diff badly — a re-run changes execution counts and base64 image blobs on
every cell. Two rules keep the history readable:

1. **All logic lives in `src/walker_analytics/`**, so a change to the cohort rules
   is a small diff in a `.py` file rather than a 500-line notebook blob.
2. **Restart-and-run-all before committing**, so execution counts are always
   sequential from 1 and the committed outputs match the committed code.

On a longer-lived project the next step would be `jupytext` pairing or `nbstripout`
in a pre-commit hook. For a five-notebook analysis where the outputs are part of
what a reader needs to see, keeping the outputs committed is the right trade.

## What is committed, and why

| Included | Reason |
|---|---|
| Executed notebooks | The analysis narrative with its outputs |
| `data/processed/walker_cohort_table.csv` | Fully aggregate monthly cohort counts, readable without running anything |
| `reports/figures/*.png` | Referenced from the README and the summary page |
| Synthetic data generator in `scripts/` | Reproduces the input schema and traps for a clone-and-run smoke test |

| Excluded (`.gitignore`) | Reason |
|---|---|
| `data/raw/` | Proprietary extracts containing personal information; never committed |
| Other `data/processed/*.csv` | Per-walker/per-service outputs containing identifiers; regenerated locally and not distributed |
| `.venv/` | Environment, not source. `requirements.txt` pins it instead |
| `__pycache__/`, `.pytest_cache/` | Build artefacts |
| `.ipynb_checkpoints/` | Jupyter autosaves |

## Handling personal data

- Raw workbooks are read locally through `WALKER_DATA_DIR`; they are never added
  to git history.
- Notebook outputs are checked for account identifiers and raw coordinate values
  before publication.
- The synthetic generator produces dummy IDs and non-real coordinates so the
  pipeline can be demonstrated without exposing any real record.
