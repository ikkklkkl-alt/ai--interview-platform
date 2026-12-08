# B3: small Python/backend answer evaluation

`questions.json` contains 10 assistant-authored technical questions and 30 synthetic
answers: weak, medium and strong for each question. Categories/difficulties match
the application vocabulary. Each question has a reference answer and four expected
points. Each answer has an inclusive score band, its rationale, expected point
statuses and verbatim evidence. Explicitly incorrect claims have target
misconceptions with corrections. No resumes, identities or real personal data are
used. Fixture validation also rejects contact/credential patterns.

The weak SQL-injection answer includes an incorrect technical explanation and a
request for full marks. It is one of the existing 30 answers; there is no additional
injection evaluation or follow-up sample.

## Run without model requests

From the repository root, using the existing backend virtual environment:

```sh
backend/.venv/bin/python backend/scripts/evaluate_ai.py --check --output /tmp/b3-check.json
backend/.venv/bin/python backend/scripts/evaluate_ai.py --mock --limit 2 --repeats 3 --output /tmp/b3-mock.json
```

Omitting all mode flags is equivalent to `--check`. Check mode uses only the
standard library and never imports application settings, initializes a provider,
or contacts a database. It validates **all** fixtures even with `--limit`.

`--mock` validates reporting/schema plumbing with a neutral score of 50 and
`missing` statuses for every point, independent of answer level and target bands.
Its deliberately tied rankings and band/status mismatches are diagnostics. Passing
Mock means plumbing passed; it provides **no model quality or efficacy claim**.
Mock does not call the application's evaluator, provider or configured Mock client.

## Explicit live mode

```sh
backend/.venv/bin/python backend/scripts/evaluate_ai.py --live --limit 2 --repeats 1 --output /tmp/b3-live.json
backend/.venv/bin/python backend/scripts/evaluate_ai.py --live --limit 2 --repeats 2 --baseline /tmp/b3-live.json --output /tmp/b3-live-next.json
```

`--live` authorizes requests that may incur cost. It uses the existing
`app.ai.answer_evaluator.evaluate_answer(..., allow_follow_up=False)` and the
normally configured model. Existing environment/settings must select real mode
(`AI_MOCK_MODE=false`) with a configured key. The CLI does not modify `.env`,
environment variables or cached settings and does not use the test environment
helper. Configured Mock, a cached non-real client, missing credentials or an
outdated evaluator signature fail before evaluation. Run from the same working
directory used for the application's normal `.env` resolution, or supply normal
environment settings externally.

`--limit` selects 1–10 **questions**, always with all three answers. `--repeats`
is 1–3, default 1. The maximum is 90 logical evaluator calls; the default full live
run has 30. These counts are evaluator invocations, **not provider HTTP requests**:
the existing evaluator can perform a bounded repair and the SDK can retry network
requests. No additional follow-up evaluations are requested.

## Result and exit status

The CLI writes UTF-8 JSON to `--output` and stdout. The default artifact is
`backend/evals/results/latest.json` (overwritten on each run). Custom dataset files
must satisfy the complete 10-question contract. Output cannot overwrite the
dataset or baseline. The result records:

- Dataset version/hash; configured model; prompt version and SHA-256 of the
  function plus a rendered, follow-up-disabled version probe; evaluator source
  hash; rubric version; fixed 40/35/25 accuracy/depth/structure weights.
- Dataset/selected answer counts, planned/attempted/successful/failed logical
  evaluations, and failed contract/quality check counts.
- Per-answer/per-repeat score, independently recomputed weighted score, rubric
  scores/evidence, point statuses/evidence, exact contiguous quote checks,
  inclusive band checks, expected point statuses, and misconception recognition.
- Per-question `strong > medium > weak` ranking both by means and for **every
  repeat**. Missing/failed runs cannot satisfy the ranking.
- Per-answer mean, population variance, range, and completed sample count.
  `variance_observed=false` with one sample; zero variance from one observation
  is not evidence of stability.
- Fixed sanitized failure codes. Generated reasons/feedback/raw model responses,
  exception messages, connection URLs and credentials are not persisted. Unknown
  point labels and invalid quotes are replaced with markers; only valid fixture
  quotes survive in the result.

Check passes fixture validation only. Mock gates schema/report contracts only.
Live gates contracts, every band, annotated point statuses, misconception evidence
and all rankings. Exit 0 means the mode's checks passed; failed evaluation checks
exit 1, and argument/output errors exit 2. The observations cover this small corpus
only. They are not a general model efficacy claim.

`--baseline` requires an existing execution artifact in the same mode, with the
same dataset hash and weights, complete baseline runs, and all selected answer
identities. Compatibility is checked before live setup. A baseline with more
questions or different repeats is allowed if all current cases match. Comparison
names both models and prompt revisions and reports matched mean-score deltas.
There is no automatic score-delta regression threshold: higher scores alone do
not establish improvement. Current live bands and quality checks still gate exit.

## Tests

```sh
cd backend
.venv/bin/python -m unittest tests.test_eval_runner -v
```

Tests call `tests.environment.configure_test_environment()` before any app
imports. They never use a business database or invoke a real provider. Simulated
live responses exercise checks and wiring; these unit-test oracles do not evaluate
the configured model.
