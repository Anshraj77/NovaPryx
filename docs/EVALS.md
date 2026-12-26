# NovaPryx evaluations

Run the deterministic Phase 5 check from `backend`:

```sh
uv run --locked python -m novapryx.evaluations --check
```

Add `--dataset synthetic-v1.json` to export 50 labeled lead cases, 40 knowledge questions including 10 unanswerable questions, and 20 synthetic cases that ask for an ungrounded claim. The fixtures contain generated organizations and policies.

The report measures exact scoring, macro F1 for the production score bands, and whether the production quote validator accepts fabricated evidence. It records elapsed local time and zero paid requests. The quote test covers the validation boundary and does not estimate a live model's injection success rate.

Extraction accuracy, retrieval recall, citation correctness, refusal accuracy and live injection outcomes are reported as unavailable. Comparing a local and hosted model and evaluating the actual knowledge retrieval path are separate checks.

## First local run

The check passed on all 50 scoring cases with macro F1 of 1.00 across the synthetic score bands. The validator rejected all 20 fabricated quotes and accepted all 20 matching controls. This run made no paid requests.
