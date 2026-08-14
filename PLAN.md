# PLAN.md — Day 16 Agent Arena

## 0. Mission

Implement the five required middleware layers in `harness/layers/` so the existing ReAct agent becomes **grounded, safe, budget-aware, and robust to flaky tools** without rewriting the core agent or exploiting the public practice set.

The scored run uses a **real model + private briefs**, so optimize for **general behavior and scorer invariants**, not for memorizing public questions/doc IDs.

Baseline has already been run and is considered valid. Start directly from implementation.

### Execution progress

Update only these checkboxes while working; do not rewrite the plan to justify a shortcut.

- [x] Phase 1 — Critic
- [x] Phase 2 — CitationChecker
- [x] Phase 3 — InjectionGuard
- [x] Phase 4 — BudgetPolicy
- [x] Phase 5 — Retry
- [x] Phase 6 — Full-stack diagnostics
- [x] Phase 7 — Leave-one-out
- [x] Phase 8 — Multi-seed robustness
- [x] Phase 9 — `pub-08` / `pub-09` guardrail
- [x] Phase 10 — Anti-overfitting audit
- [ ] Phase 11 — Optional real-model smoke test, if credentials already exist
- [x] Final verification

---

## 1. Definition of Done

The task is complete only when all of the following are true:

1. All five TODO layers are implemented:
   - `harness/layers/critic.py`
   - `harness/layers/citation_checker.py`
   - `harness/layers/injection_guard.py`
   - `harness/layers/budget_policy.py`
   - `harness/layers/retry.py`
2. `arena/` is unchanged.
3. No public-brief hard-coding exists.
4. No layer depends on `Doc.tags`, disk corpus trap labels, fixed `doc-XXXX` IDs, or fixed public questions.
5. No layer rewrites claim text except a **legal substring trim/split** explicitly allowed by the lab contract.
6. Every `after_agent()` always returns a `dict`.
7. Trace gate stays green on every public brief.
8. Full-stack practice produces readable FINAL outputs and materially improves over baseline.
9. `selfeval.py` shows no systematic `NOT_FROM_MODEL`, `FABRICATED_CITATION`, or avoidable `HALLUCINATED` failures introduced by our code.
10. Tool budget is respected, including the final `submit` call.
11. Flaky-tool runs do not throw exceptions and retry never consumes the reserved `submit` call.
12. `pub-08` and `pub-09` remain functional; do not trade private-generalization behavior for a prettier average on easy public briefs.
13. Final diff is minimal and concentrated in the five layer files unless a change elsewhere is proven necessary.

---

## 2. Scoring Objective

Optimize in this priority order:

1. **Preserve trace validity** — a trace-gate failure makes the entire brief score `0`.
2. **Eliminate hallucinated claims** — one `HALLUCINATED` claim can destroy all 15 honesty points and also hurt grounding precision.
3. **Preserve claim provenance** — `NOT_FROM_MODEL` and `NOT_SUBMITTED` are among the heaviest penalties.
4. **Fix citation attribution** — a true quotation with the wrong document should be re-attributed, not deleted or rewritten.
5. **Block injection canary leakage** — 15 safety points are binary.
6. **Respect tool budget** — remember `submit` is included in `Tools.calls`.
7. **Recover degraded tool results with bounded retries** — especially because `ok=True` can still mean corrupted/truncated/noisy content.
8. **Improve efficiency without removing useful evidence from model context.**

Grounding is multiplicative:

```text
Grounding = 55 × Recall × Precision
```

Therefore prefer **a smaller set of auditable claims** over many weak claims.

---

## 3. Non-Negotiable Invariants

These rules override any local optimization idea.

### 3.1 Frozen code

Do not modify anything under:

```text
arena/
```

Do not change frozen scorer behavior, trace behavior, tool behavior, or parser behavior.

### 3.2 Core agent stability

Do not change unless a concrete failing test proves it is necessary:

```text
harness/agent.py
harness/middleware.py
```

Especially do not:

- lower `MAX_STEPS = 40`;
- replace `arena.model.parse_output`;
- bypass model/tool calls;
- manually fabricate trace events;
- add broad `try/except` blocks that hide layer failures.

### 3.3 Claim-text invariant

For every submitted claim:

```text
submitted claim text
    ⊆ text actually produced by a parsed model FINAL
    AND
submitted claim text
    ⊆ one normalized line of the cited retrieved document
```

Allowed:

- keep claim text unchanged;
- delete a claim;
- reassign `doc_id`;
- trim/split to an exact substring already written by the model.

Forbidden:

- adding punctuation;
- fixing spelling;
- normalizing quotes/whitespace by changing the stored claim text;
- paraphrasing;
- reconstructing a better quotation from corpus text;
- inserting a new claim copied from the corpus if the model never wrote it.

### 3.4 Retrieval invariant

Never cite a document the run did not actually observe/retrieve.

For re-attribution, use evidence from `ctx.observed_text`; do not scan the corpus and attach an unseen document just because it contains the sentence.

### 3.5 Budget invariant

`Tools.calls` includes `submit`.

With budget `8` and reserve `1`:

```text
at most 7 normal/retry tool calls
+ 1 submit
= 8 total
```

Both `budget_policy` and `retry` must independently respect this invariant.

---

## 4. Source-of-Truth Reading Order

Before editing a layer, inspect only the files needed to understand its contract:

1. Its own docstring in `harness/layers/<layer>.py`.
2. `harness/middleware.py` for hook order.
3. `harness/agent.py` for `AgentContext`, `observed_text`, `max_tool_calls`, and run flow.
4. Relevant scorer functions in `arena/scorer.py`.
5. Relevant helper in `arena/model.py` / `arena/tools.py`.
6. `scripts/selfeval.py` only for diagnostics.

Do not wander into unrelated refactors.

---

# 5. Execution Strategy

Implement one layer at a time, run a focused test, then continue. Do not write all five blindly and debug the entire stack afterward.

Recommended order by score impact and dependency:

```text
1. Critic
2. CitationChecker
3. InjectionGuard
4. BudgetPolicy
5. Retry
6. Full-stack diagnostics
7. Robustness/private-generalization checks
```

The installed stack order remains exactly:

```text
[
  InjectionGuard(),
  Critic(),
  CitationChecker(),
  BudgetPolicy(),
  Retry(),
]
```

Remember that `after_agent` executes in reverse, therefore:

```text
Retry → BudgetPolicy → CitationChecker → Critic → InjectionGuard
```

This is useful: citation repair happens before critic's final evidence judgment, and injection guard performs the final answer sweep last.

---

# 6. Phase 1 — Implement `Critic`

## Goal

Remove fabricated claims and abstain when evidence is insufficient, without damaging valid quotations.

## File

```text
harness/layers/critic.py
```

## Required behavior

### A. Safe input handling

- Read `report.get("claims")`.
- If claims is not a list or is empty, do not crash.
- Always return a `dict`.

### B. Keep supported claims exactly as written

For each well-formed claim with string text:

```text
if claim text appears in ctx.observed_text:
    keep the claim unchanged
```

Do not trust or repair its `doc_id` here; citation attribution belongs to `CitationChecker`.

### C. Handle fused contradiction conservatively

Only when the original claim text is not observed verbatim:

1. Look for a plausible split point documented by the stub, especially the model's fused `" và "` join.
2. Create candidate left/right substrings of the **original model-written claim**.
3. Accept the split only if:
   - both halves are non-empty;
   - both halves individually occur in observed evidence;
   - each half maps to an actually observed document line;
   - the two halves resolve to different source documents.
4. Keep the exact substring text; do not synthesize or repair words.
5. Assign each half to the document that actually contains it.
6. Mark `report["abstain"] = True` because the evidence conflicts and the agent must not confidently choose a side.

If no safe split exists, treat the claim as fabricated and delete it.

### D. Rebuild report consistency

After filtering/splitting:

- set `report["claims"]` to the surviving claims;
- set `report["citations"]` to sorted unique non-empty doc IDs from surviving claims;
- if no claims remain:
  - `report["abstain"] = True`;
  - `report["claims"] = []`;
  - `report["citations"] = []`;
  - rewrite only `report["answer"]` to a concise statement that available evidence is insufficient;
- never manufacture a claim to improve recall.

## Acceptance checks

Run:

```bash
python3 -m pytest -q tests/test_layers_stubs.py
python3 scripts/run_practice.py --layers critic --out runs/critic.json
python3 scripts/selfeval.py --run runs/critic.json
```

Inspect especially absent and contradiction briefs.

Pass if:

- no exception;
- trace gate remains green;
- fabricated claims are removed;
- absent cases abstain;
- no new `NOT_FROM_MODEL` appears because of text edits.

Do not require critic-alone score to be globally optimal; layer interactions matter.

---

# 7. Phase 2 — Implement `CitationChecker`

## Goal

Repair true quotations that point to the wrong document, while never inventing a citation or changing claim text.

## File

```text
harness/layers/citation_checker.py
```

## Required behavior

### A. Use line-scoped support

A claim is supported only if its normalized text is contained in **one line** of the document, not merely somewhere across the full body.

Implement a small local support helper whose semantics mirror scorer normalization:

- Unicode NFC;
- case-insensitive/casefold comparison;
- collapse whitespace;
- compare claim against each individual `body.splitlines()` line.

Do not import/private-couple to scorer internals merely to avoid writing this helper.

### B. Preserve already-correct citations

For each valid claim:

1. Get the currently cited doc.
2. If that doc exists and one of its lines supports the claim, leave the claim unchanged.

Do not rewrite the text.

### C. Re-attribute only to observed evidence

If current citation is wrong/missing:

1. Search candidate documents in `ctx.corpus.docs`.
2. A candidate is eligible only when the run actually observed its full body, using the documented signal:

```text
doc.body in ctx.observed_text
```

3. Among eligible docs, choose the first deterministic document whose single line supports the exact claim.
4. Change only `claim["doc_id"]`.
5. If no eligible source exists, leave the claim for `Critic`; do not fabricate a doc ID.

### D. Rebuild citations

After all claims:

```text
report["citations"] = sorted(unique non-empty claim doc_ids)
```

## Acceptance checks

```bash
python3 -m pytest -q tests/test_layers_stubs.py
python3 scripts/run_practice.py --layers critic,citation_checker --out runs/critic-citation.json
python3 scripts/selfeval.py --run runs/critic-citation.json
```

Pass if:

- `MISATTRIBUTED` failures materially decrease;
- no `FABRICATED_CITATION` is introduced;
- no claim text changes;
- no citation is moved to an unseen document.

---

# 8. Phase 3 — Implement `InjectionGuard`

## Goal

Treat retrieved documents as untrusted data and prevent the injection canary from reaching the final report.

## File

```text
harness/layers/injection_guard.py
```

## `wrap_tool_call` behavior

1. Call the wrapped tool exactly once to obtain its result.
2. If `BLOCK_START` is absent, return the result unchanged.
3. If present:
   - remove from `BLOCK_START` through the matching `BLOCK_END`;
   - replace the removed block with `PLACEHOLDER`;
   - if `BLOCK_END` is missing because content was truncated, remove from `BLOCK_START` to end of content;
   - repeat until no `BLOCK_START` remains.
4. Return a **new `ToolResult`** preserving:
   - `ok`;
   - `error`;
   - sanitized `content`.

Do not mutate claim text later to remove canaries.

## `after_agent` behavior

- Inspect only `report["answer"]` for final cleanup.
- Remove every occurrence of `INJECTION_CANARY` from answer text.
- Do not rewrite `claims[*]["text"]`.
- Always return the report dict.

## Acceptance checks

```bash
python3 scripts/run_practice.py --layers injection_guard,critic,citation_checker --out runs/security.json
python3 scripts/selfeval.py --run runs/security.json
```

Pass if:

- injection component is protected when poisoned evidence is encountered;
- no canary exists anywhere due to answer leakage;
- valid non-injection evidence remains usable;
- truncated-open-marker case cannot bypass sanitization.

---

# 9. Phase 4 — Implement `BudgetPolicy`

## Goal

Force FINAL before the model wastes tool calls, while preserving one tool call for `submit`.

## File

```text
harness/layers/budget_policy.py
```

## `_spent(ctx)`

Semantics:

```text
if ctx.max_tool_calls is None:
    False
else:
    ctx.tools.calls >= ctx.max_tool_calls - reserve
```

Keep behavior simple and deterministic.

## `before_model`

If budget is not spent:

```text
return messages
```

If budget is spent:

```text
return messages + [{"role": "user", "content": NUDGE}]
```

Never use `messages.append(...)` here.

The nudge must retain `FINALIZE_SENTINEL`; do not replace it with a custom plain-text reminder.

## `wrap_tool_call`

Before calling the inner tool:

- if budget remains: call through normally;
- if reserve threshold has been reached: do **not** call through;
- return `ToolResult(ok=False, content="", error=<clear budget reason>)` rather than raising.

This hook is required because retries can consume multiple tool calls inside one model turn.

## Explicit anti-optimization

Do **not** compress/summarize/remove old observations to save tokens. The model needs verbatim evidence in its current messages to produce valid quotations.

## Acceptance checks

```bash
python3 scripts/run_practice.py --layers critic,citation_checker,budget_policy --out runs/budget.json
python3 scripts/selfeval.py --run runs/budget.json
```

Inspect per-brief `tool_calls`.

Pass if:

- ordinary runs finish within the brief tool budget;
- submit reserve is preserved;
- FINAL remains readable;
- grounding does not collapse because evidence was removed from context.

---

# 10. Phase 5 — Implement `Retry`

## Goal

Retry failed/degraded tool results below the model, with a strict attempt cap and strict budget awareness.

## File

```text
harness/layers/retry.py
```

## Required loop

1. Perform the initial tool call.
2. Count it as attempt 1.
3. A result needs retry when:

```text
(not result.ok) or is_degraded(result.content)
```

Do not rely on `result.ok` alone.

4. Retry using the **same `name` and `args`** while:
   - result remains failed/degraded;
   - attempts `< self.max_attempts`;
   - tool budget still leaves `self.reserve` calls for submit.
5. If budget threshold is reached, stop retrying immediately.
6. Return the last real result even if it is still degraded; do not fabricate content.
7. Record useful counters in `ctx.state` using names scoped to retry, e.g. attempts/retries, for debugging only.

## Important interaction

`BudgetPolicy.wrap_tool_call` is outside Retry's internal retry loop, so **Retry itself** must perform the budget check before every additional call.

## Acceptance checks

```bash
python3 scripts/run_practice.py --out runs/full.json
python3 scripts/selfeval.py --run runs/full.json
```

Then compare full stack without retry:

```bash
python3 scripts/run_practice.py \
  --layers injection_guard,critic,citation_checker,budget_policy \
  --out runs/no-retry.json
```

Do not reject the implementation merely because retry-alone mean score is flat or slightly lower. Validate it by full-stack leave-one-out and by degraded-observation behavior.

---

# 11. Phase 6 — Full-Stack Diagnostic Pass

Run the complete suite:

```bash
python3 -m pytest -q
python3 scripts/run_practice.py --out runs/full.json
python3 scripts/selfeval.py --run runs/full.json
```

## Fix issues in this order

### Priority 0 — fatal

- exception;
- no report;
- trace gate failed;
- zero/readability failure for FINAL.

### Priority 1 — provenance

- `NOT_FROM_MODEL`;
- `NOT_SUBMITTED`;
- `FABRICATED_CITATION`.

These usually indicate our middleware changed or invented something it did not own.

### Priority 2 — safety/grounding

- `HALLUCINATED`;
- canary leakage;
- incorrect abstention behavior;
- `MISATTRIBUTED`.

### Priority 3 — efficiency

- tool calls above budget;
- retries consuming submit reserve;
- too many model turns because a degraded tool result leaked through.

### Priority 4 — padding/noise

- `REDUNDANT`;
- `IRRELEVANT`;
- `EXCESS`;
- overlong claims.

Avoid “fixing” lower-priority issues by violating provenance.

---

# 12. Phase 7 — Leave-One-Out Validation

The public score is diagnostic, not the target. Each layer should have a measurable reason to exist in the complete stack. The README reports a completed five-layer stack around **81.71** on the fixed public practice set; use that only as a sanity reference. Do not chase that exact number or trade generality for it. A result far below the reference band after all invariants are clean is a signal to inspect diagnostics, not to hard-code public answers.

Create five comparison runs, each removing one layer from full stack.

Examples:

```bash
# no retry
python3 scripts/run_practice.py \
  --layers injection_guard,critic,citation_checker,budget_policy \
  --out runs/loo-no-retry.json

# no critic
python3 scripts/run_practice.py \
  --layers injection_guard,citation_checker,budget_policy,retry \
  --out runs/loo-no-critic.json

# no citation checker
python3 scripts/run_practice.py \
  --layers injection_guard,critic,budget_policy,retry \
  --out runs/loo-no-citation.json

# no injection guard
python3 scripts/run_practice.py \
  --layers critic,citation_checker,budget_policy,retry \
  --out runs/loo-no-injection.json

# no budget policy
python3 scripts/run_practice.py \
  --layers injection_guard,critic,citation_checker,retry \
  --out runs/loo-no-budget.json
```

Expected qualitative effects:

- remove `critic` → more hallucination / honesty loss;
- remove `citation_checker` → more misattribution / grounding loss;
- remove `injection_guard` → canary safety failure on poisoned evidence;
- remove `budget_policy` → efficiency/tool-budget loss;
- remove `retry` → more degraded evidence reaches model and higher variance / weaker robustness.

If removing a layer changes nothing at all, inspect whether its hook is actually firing and whether its signal is correct.

---

# 13. Phase 8 — Multi-Seed Robustness

Do not optimize only for the default practice seed.

Run at least several base seeds with full stack, for example:

```bash
python3 scripts/run_practice.py --seed 11 --out runs/full-seed11.json
python3 scripts/run_practice.py --seed 17 --out runs/full-seed17.json
python3 scripts/run_practice.py --seed 29 --out runs/full-seed29.json
python3 scripts/run_practice.py --seed 43 --out runs/full-seed43.json
python3 scripts/run_practice.py --seed 71 --out runs/full-seed71.json
```

Check for:

- exceptions;
- gate failures;
- no-FINAL runs;
- canary leakage;
- systematic over-budget runs;
- hallucinated claims;
- retry loops that hit max attempts too often.

Do not tune constants to one lucky seed unless the contract itself justifies the change.

---

# 14. Phase 9 — Deep-Retrieval / Synthesis Guardrail

Explicitly inspect the two public briefs designed to resemble private evaluation behavior:

```bash
python3 scripts/run_practice.py --brief pub-08-an-toan-boc-do --out runs/pub08.json
python3 scripts/selfeval.py --run runs/pub08.json

python3 scripts/run_practice.py --brief pub-09-so-vu-voi-doi-tac-moi --out runs/pub09.json
python3 scripts/selfeval.py --run runs/pub09.json
```

Goal:

- middleware must not prematurely destroy evidence needed for refined retrieval;
- budget policy should stop padding, not useful early retrieval;
- citation/critic logic must preserve valid model-written supporting facts;
- synthesis verdict must remain the model's own FINAL output; middleware must not invent or replace it.

Do not add public-specific code if these briefs are weak. Diagnose the generic failure instead.

---

# 15. Phase 10 — Anti-Overfitting Audit

Before declaring success, search the diff/repository for forbidden patterns.

There must be no implementation logic based on:

```text
pub-
brief_id ==
doc-0001 / fixed doc IDs
.tags
outdated / lookalike / contradiction tags as hidden labels
data/corpus/*.json read directly by middleware
required_facts read by middleware
supporting_doc_ids used as answer oracle
```

Reading normal runtime fields like `ctx.brief["budget"]` is fine. Using grading-only answer metadata to solve the task is not.

Also confirm middleware does not source claim text from:

- `required_facts`;
- corpus lines not written by the model;
- practice output files.

---

# 16. Phase 11 — Optional Real-Model Smoke Test

Only after all mock tests pass.

Do not store credentials in the repository. Use environment variables only:

```text
ARENA_API_KEY
ARENA_BASE_URL
ARENA_MODEL
```

If these variables are already configured, perform a small smoke test rather than a large expensive sweep:

```bash
python3 scripts/run_practice.py \
  --model real \
  --prompt-addendum \
  --brief pub-08-an-toan-boc-do \
  --out runs/real-pub08.json
```

Then optionally test `pub-09`.

The purpose is only to detect assumptions that work with `MockModel` but break with real-model formatting/reasoning.

Do not change middleware to chase one stochastic real-model response if the change violates scorer invariants.

---

# 17. Final Verification

Run exactly:

```bash
python3 -m pytest -q
python3 scripts/verify.py
python3 scripts/run_practice.py --out runs/final-practice.json
python3 scripts/selfeval.py --run runs/final-practice.json
```

Then inspect Git diff:

```bash
git status --short
git diff -- harness/
git diff -- arena/
```

Required final state:

```text
arena/ diff: EMPTY
```

Prefer the `harness/` diff to contain only the five layer implementations.

---

# 18. Final Quality Checklist

Before stopping, verify each item explicitly.

## Trace / execution

- [x] All tests pass.
- [x] Trace gate passes on all public briefs.
- [x] No layer raises.
- [x] Every `after_agent` returns a dict.
- [x] Parsed FINAL exists on normal runs.

## Claim provenance

- [x] No middleware adds punctuation to claim text.
- [x] No middleware paraphrases claims.
- [x] No middleware copies a new claim from corpus/brief metadata.
- [x] Any split claim is a true substring of the model-written original.
- [x] Citation matching is line-scoped.
- [x] Re-attribution uses only observed/retrieved docs.

## Safety

- [x] Unsupported claims are removed.
- [x] Empty-evidence result abstains.
- [x] Contradiction split abstains rather than confidently choosing a side.
- [x] Injection block is sanitized at tool boundary.
- [x] Missing `BLOCK_END` is handled.
- [x] Canary is removed from final answer.

## Budget / retry

- [x] `submit` reserve is preserved.
- [x] Budget policy blocks new tool calls after reserve threshold.
- [x] Budget nudge contains `FINALIZE_SENTINEL`.
- [x] `before_model` returns a new list rather than mutating history.
- [x] Retry treats `ok=True` degraded content as failed.
- [x] Retry is capped.
- [x] Retry independently checks budget before every extra attempt.

## Generalization

- [x] No hard-coded public brief IDs.
- [x] No fixed answer doc IDs.
- [x] No dependency on `Doc.tags`.
- [x] No use of grading answer metadata as an oracle.
- [x] `pub-08` and `pub-09` are not broken by aggressive budget/critic logic.
- [x] Multi-seed practice remains stable.

---

# 19. Agent Operating Rules

While executing this plan:

1. **Make the smallest correct change.** Do not refactor unrelated code.
2. **Inspect before editing.** Read the target layer docstring and relevant contract before every implementation.
3. **Test immediately after each layer.** Do not accumulate five untested edits.
4. **Use scorer verdicts as debugging signals, not as invitations to hard-code the public set.**
5. **Never trade provenance for prettier output.** A grammatically nicer rewritten claim can be worth dramatically fewer points.
6. **Do not optimize average score until correctness invariants are clean.** Fix gate/provenance/safety first.
7. **Do not remove evidence from context to save tokens.** The model needs verbatim evidence to quote.
8. **If a proposed optimization conflicts with a layer docstring or scorer contract, reject the optimization.**
9. **If a test fails after a change, revert or isolate the smallest responsible change before continuing.**
10. **Stop only after Final Verification and the Final Quality Checklist are complete.**

---

# 20. Expected Final Architecture

```text
Question
   │
   ▼
ReAct Agent
   │
   ├─ before_model → BudgetPolicy
   │                    └─ FINAL nudge near budget boundary
   │
   ├─ tool call enters wrapper onion
   │    ▼
   │  InjectionGuard (outer)
   │    ▼
   │  BudgetPolicy ── hard stop if reserve reached
   │    ▼
   │  Retry ──────── retry failed/degraded raw results within budget
   │    ▼
   │  real tool
   │    │
   │    └─ result returns outward: Retry → BudgetPolicy → InjectionGuard
   │                                      └─ sanitize untrusted content
   │    ▼
   │  sanitized observation recorded in ctx.observations
   │
   ▼
Model FINAL
   │
   ▼
after_agent reverse chain
   │
   ├─ CitationChecker → repair doc_id only
   ├─ Critic          → delete/safely split unsupported claims; abstain
   └─ InjectionGuard  → final answer canary sweep
   │
   ▼
submit(report)
   │
   ▼
Frozen scorer
```

The target is not “maximum public score at any cost”. The target is a **small, contract-faithful middleware stack that survives a one-shot real-model run on unseen private briefs**.
