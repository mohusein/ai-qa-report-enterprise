# Local speaker-role release validation

This offline command compares a candidate transcript against a person's independent audio review. It never contacts a model, server or database, starts jobs, grades calls, or updates saved evaluations. A passing result applies only to the reviewed recording; it is not approval to deploy or evidence of accuracy across all calls.

## Establish the reference

Use the complete local audio for lead 3120721 as the first pilot. Generate a private pending template:

```powershell
python speaker_role_validation.py --candidate <private-candidate.json> --audio <local-recording.mp3> --write-template <new-private-review.json>
```

A reviewer must listen to the recording and independently fill each utterance's `participant_id` and `expected_role` (`agent`, `homeowner` for customer, or `banker` for transfer specialist). Identify physical people consistently across the recording, especially before and after handoffs. Do not copy the model's proposed labels as ground truth. If speech is ambiguous, keep the review pending and record the uncertainty outside the role fields. Record `reviewed_by` and `reviewed_at`, then set `review_status` to `reviewed` only after completing the audio check. Keep audio, transcripts, names and review files out of Git.

## Run the gate

For offline ASR replay, `speaker_alignment.py --aligned <private-aligned.json> --output <new-private-aligned.json>` repairs a point-timed numeric prefix only when its immediately adjacent comma/decimal continuation has a measured interval with the same boundary in the same segment. Run this before word-to-speaker assignment, then generate a new review template for the resulting transcript. It never adds time, assigns identity, overwrites the source, or repairs unrelated untimed speech. The live service is unchanged by this offline utility.

```powershell
python speaker_role_validation.py --candidate <private-candidate.json> --audio <local-recording.mp3> --reference <private-review.json>
```

Exit 0 means this candidate matches the supplied complete reference. Exit 1 means pending or failed validation. The gate binds the reference and candidate to the actual audio hash and unchanged transcript text/timing. It reports role mismatches, unresolved roles/IDs, invalid durations and acoustic clusters merged across reviewed participants. No missing labels are inferred. Zero-duration utterances need alignment or explicit further investigation; do not invent durations to pass the gate. A role-only change or cluster renumbering can reuse the reference; changed text/timing requires renewed review.

## Release sequence

1. Confirm the candidate for 3120721 against reviewed audio, then test additional recordings: different agents, specialist handoffs, noisy audio, overlap, short replies and multiple people using the same phone. Freeze a holdout set that was not used to tune the rules.
2. Reproduce each defect, fix it on its own branch, and retain negative tests for ambiguity, conflicting identities, missing evidence and unknown voices. PR #99 covers placeholder identities; PR #100 covers ambiguous identity questions.
3. For the initial reviewed pilot, require complete reference coverage, no incorrect role assignments or merged identities, and valid timed evidence. Agree broader release coverage and tolerances with the team before claiming production readiness.
4. Replay provider, chunk combination, canonical transcript and grading evidence validation locally. A role gate pass alone does not prove the grading decision is correct. Do not make paid model requests, persist previews or regrade historical calls without separate authorization.
5. Review draft PRs and deploy only after approval. Preserve rollback and compare saved-grade fingerprints; do not resume ingestion workers merely to verify a deployment.

## Keep grading moving

Use the existing manual-review flow for affected calls after a reviewer listens to the audio and records a supported decision. Continue automated processing where the existing evidence and attribution safeguards permit it. Preserve supported criterion findings, but keep required ambiguous criteria under review and do not manufacture a final automatic score. Future dual-channel recordings can make separation more reliable; the available 3120721 recording is mono. Do not establish a customer's identity from speaking order or qualification-question behavior alone.

## Contextual role evidence

`context_speaker_roles.infer_context_roles` adds explainable, per-utterance hypotheses to the local speaker-preview pipeline after source-name recovery and customer identity checks. It combines anchored staff voices, financial qualification questions and adjacent distinct-voice answers, staff responsibilities, and source-confirmed handoffs followed by direct professional introductions. Question counts and speaking order alone never establish a role. Customer questions do not establish staff identity.

The hypotheses are available under `speaker_attribution.context_role_analysis` in preview provenance (and `contextual_role` in the raw local result). These fields are separate from `speaker_role` and acoustic IDs. They are explicitly `inferred_only`, carry `grading_authorized: false`, and do not alter the canonical grading transcript, review status, source evidence, or scores. Reviewed attribution is untouched. Conflicting roles, collision exclusions, missing identities and invalid intervals remain unresolved; a reused customer/staff voice requires acoustic review. This does not repair diarization or certify a model-produced timeline.

For validation, rebuild candidates from cached ASR/diarization and source metadata before loading human references. Compare role hypotheses to reviewed utterance labels only when text/index correspondence is exact. Report incorrect suggestions and abstentions as well as added coverage; keep the baseline's existing errors visible. Recordings used to develop rules are development cases, not an independent holdout or proof of production accuracy. Partial turn reviews cannot supply a complete reference. Re-run the unchanged audio-bound gate on fully reviewed candidates; contextual hypotheses alone cannot satisfy it.
