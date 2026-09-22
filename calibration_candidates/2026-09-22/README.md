# Blue grading candidates: OpenAI transport and Sterling calibration

These are **review candidates, not an application deployment**. GitHub main and the deployed grading image have different source baselines, and the original working checkout has an unfinished rebase. This package preserves the tested changes against the exported deployment source without replacing unrelated application files or resolving that rebase implicitly.

## Candidates

- `openai-blue-v6.patch`: OpenAI-only transport, strict structured judgments, independent semantic audit, shared scoring interpretation, reviewed audio speaker overlays, protected baseline, atomic grade history, and preservation of manual decisions and displayed scores. Includes the 112-test targeted suite.
- `sterling-blue-v2.patch`: metadata-selected Sterling Financial identity and its unsecured-debt, informational conditional-path, and optional-income rules. Explicit other clients remain unchanged; transcript keywords do not select Sterling. Includes 40 Sterling tests.

The candidates were tested **separately**. Both alter `program_calibration.py`; do not apply them sequentially or describe them as a tested combined release. Integration and combined tests remain required before a combined deployment.

Versions:

- OpenAI candidate: `openai-audio-evidence-v6-blue-20260918`.
- Individually released OpenAI pilot: `openai-audio-evidence-v6-blue-20260918-pilot1`.
- Existing non-Sterling rubric: `DEBT-CONSUMER-RELIEF-2026-08-27-v3`.
- Sterling candidate: `DEBT-STERLING-FINANCIAL-BLUE-2026-09-17-v2`.
- Speaker evidence: `openai-audio-speakers-20260918-v1`.

Legacy source filenames containing `grok` or `xai` remain for import compatibility. The controlled candidate uses the official OpenAI endpoint, rejects a missing OpenAI key or incompatible endpoint, and does not fall back to Grok. The pilot used GPT-5.4; this does not assert that all application defaults were migrated from GPT-5.4 mini.

## Validation and operational result

On September 22, 2026, all 112 targeted OpenAI/evidence/preservation tests and all 40 Sterling tests passed again. See `validation.json`. The earlier broader Sterling comparison had 188 passes and 28 failures also present in its unmodified baseline; it introduced no additional failures. Passing synthetic tests does not establish that real-call model judgments are correct.

One individually validated OpenAI evaluation was saved at 92.31, with its prior evaluation archived. The protected baseline remains 96.15. Subsequent samples were held for missing transcript content, uncertain speaker attribution, or disagreements between grading and audit. The interrupted queue bookkeeping is complete, with 1,475 evaluations still queued. No grades were changed during that finalization.

The full regrade gate remains closed. Sterling has not been deployed and its representative real-call shadow validation is still outstanding. Historical grades and manual decisions must remain traceable. A numeric score must not be published when evidence or attribution validation fails.

## Reproduce safely

Use a separate source directory populated from the approved deployed-source archive whose SHA-256 appears in `manifest.json`. That archive is deliberately not included here. Use the deployment's Python dependency environment. For each candidate, start from a **fresh copy** of that baseline, then run:

```text
git apply --check /path/to/openai-blue-v6.patch
git apply /path/to/openai-blue-v6.patch
python -m pytest tests/test_speaker_evidence.py tests/test_openai_provider_switch.py tests/test_xai_grading.py tests/test_grok_rollout.py tests/test_grok_controlled_regrade.py tests/test_blue_regrade_batch.py tests/test_evidence_timestamps.py tests/test_evidence_verbatim.py tests/test_evidence_ambiguous_timestamps.py tests/test_evidence_fragment_context.py tests/test_source_policy.py tests/test_debt_range_calibration.py tests/test_manual_review.py
```

For the separate Sterling baseline copy:

```text
git apply --check /path/to/sterling-blue-v2.patch
git apply /path/to/sterling-blue-v2.patch
python -m pytest tests/test_sterling_calibration.py tests/test_sterling_semantic_audit.py
```

Do not execute the historical operational entry points as a new rollout: their model, evaluation identifiers, directories, and approval gates describe the controlled pilot. Prepare a new reviewed manifest and take a verified database/configuration backup for any future deployment. Review speaker evidence against audio, validate representative shadows, compare judgments with transcripts, and preserve manual overrides before releasing additional grades.

Production recordings, transcripts, speaker-review artifacts containing dialogue, credentials, database backups, and private runtime configuration are excluded from this GitHub package.

Official API references: [speaker diarization](https://developers.openai.com/api/docs/guides/speech-to-text#speaker-diarization) and [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4).
