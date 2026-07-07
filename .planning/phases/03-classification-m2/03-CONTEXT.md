# Phase 3: Classification (M2) - Context

**Gathered:** 2026-07-07
**Status:** Ready for planning

<domain>
## Phase Boundary

Classify the **unique-object remainder** (post-dedup, post-M1 Tier-1 disposition) into taxonomy
placements via a **deterministic Tier-1 rules engine** then a **local-only Tier-2 LLM**, running
*both* stages the LLM now owns:

1. **Tier-2 disposition** of ambiguous directories/trees — metadata signals only, pre-ingest
   (DD-2); separates OS/app scaffolding from user data buried in ad-hoc machine backups (G-11).
   This is the M1-deferred half (M1 was Tier-1 disposition only; anything no rule confidently
   skipped defaulted to `keep`).
2. **Tier-2 placement** of the kept set into the frozen nine-bucket taxonomy — metadata + bounded
   content excerpts read from the CAS.

Every classification is fully auditable (`tier`, `rule_id | model+prompt_version`, `input_digest`,
timestamp) and re-run idempotent (FR-C5), and the run's compute is bounded and *validated* against
the NFR-7 ~2-week full-corpus ceiling. Delivers the SPEC §15 **M2 milestone**.

**In scope (M2 requirements):** FR-Q4, FR-C1, FR-C2, FR-C3, FR-C4, FR-C5, FR-C7, NFR-7, NFR-11 —
**plus** the optionals the user pulled in (see D3-06..D3-09): FR-C8, FR-S10, FR-C6, FR-Q5.

**M2 gate (SPEC §15 / ROADMAP):** ≥80% Tier-1 coverage of unique objects · 1k-object pilot review
acceptable (asymmetric bar, D3-10) · NFR-7 projection validated.

**Explicitly NOT this phase:**
- **`plan` / `review` / `apply`** archive materialization, deterministic collision resolution,
  metadata restoration (FR-P7), HTML review packs (FR-P2), Gate-2 placement *approval* UX → Phase 4
  (M3). M2 *produces* placement classifications + populates the review queue; it does not materialize
  or run the full Gate-2 approval surface.
- **Time Machine *folding* materialization** (FR-C10) → Phase 4. TM members are already force-kept
  (M1 detection) and are filtered *out* of the LLM's decision space here (D3-04).
- **Photo date-organization / companion pairing** (FR-F*) → Phase 5. (categories.yaml maps camera-EXIF
  images to `memories/photos` as a Tier-1 kind hint, but date-structured placement is M4.)
- **`verify-archive` / `verify-drive` / `retire`** → Phases 4/6.
- **INGEST watcher, auto-apply policy** → Phase 7. (M2's classifier is reused there, but the watcher,
  its policy, and `INGEST/<node>/` confidence boosts are M6.)
- **Near-duplicate photo/video review** (OR-1/OR-2) → M4/post-M5.

</domain>

<decisions>
## Implementation Decisions

### Local model, runtime & provider (OR-6 — the M2 gate)
- **D3-01: Primary Tier-2 target = a Qwen2.5-14B-class model running under MLX on Apple Silicon
  (32–64GB).** MLX is the fastest local path on the user's hardware. Model is *pinned* (not a broad
  benchmark shortlist): target one known-strong structured-output model and **document the model
  dependency** rather than proving wide model portability in M2. Rationale: Qwen 2.5 14B handles
  JSON prompting/structured output well and fits comfortably in 32–64GB unified memory.
- **D3-02: MLX is served over its OpenAI-compatible endpoint and reached through the NFR-11
  OpenAI-compatible adapter — no new adapter code path for the primary.** The provider abstraction
  (`classify_batch(items, prompt_version)`, `estimate_run(items)`, capabilities probe) is the ONLY
  Tier-2 access path; MLX is a config choice, not a code path (NFR-11, DD-12).
- **D3-03: Cross-OS fallback adapter = native Ollama.** MLX is Apple-only; the Ollama native adapter
  is the second, portable runtime that (a) proves the abstraction isn't MLX-locked for NFR-12, and
  (b) gives the NFR-11 IT its "≥2 real local adapters producing identical catalog effects" second
  *code path* for free. Ollama has first-class structured outputs + GBNF.
- **D3-04: The two forced overrides are filtered UPSTREAM and never shown to the LLM.** Sensitive
  objects (FR-S11) and Time Machine members (FR-C10) are pre-decided `keep` and excluded from the
  model's decision space; assert this as a stated invariant in the prompt for defence-in-depth.
- **D3-05: Structured-output posture (research-settled, restated as constraint):** single source of
  truth = the FR-C4 schema → generate both a GBNF grammar and a JSON-schema artifact. Enforce
  constrained decoding *where the runtime supports it* (Ollama GBNF/`format:`-schema); **capability-probe
  the MLX endpoint per NFR-11 and downgrade to parse-repair if it only biases, not enforces.**
  Constrain only the structural/enum fields, leave `rationale` as a free-text scratchpad, run at
  temperature ≈0. Retry ladder: max ~2 repair-prompt attempts → batch→single-object fallback → route
  to review queue as `needs_review` (never drop, never duplicate; retry reuses the same `input_digest`).

### M2 scope — optionals pulled in
- **D3-06: FR-C8 run-estimator + hard caps — IN (effectively required).** Estimator: object count →
  token estimate → projected wall-clock at measured tokens/s; hard caps: max objects, max hours per
  run. This is *how* the NFR-7 ceiling is enforced and *how* the M2 gate "NFR-7 projection validated"
  is even measurable. The retry-overhead figures from D3-05 feed the estimator's math.
- **D3-07: FR-C7 feedback loop — IN.** Manual pilot corrections compile into few-shot exemplars /
  new Tier-1 rules that improve later batches. The prompt templates already reserve a 3–8 slot
  exemplar block for exactly this; M2 gate criterion 4 names it. Corrections that harden into Tier-1
  rules also lift the ≥80% coverage number over time.
- **D3-08: FR-S10 thumbnail sidecars + FR-C6 vision-assisted image classification — IN. ⚠ Heaviest
  add — flagged for research/planning.** Implies: a **second, vision-capable MLX model** alongside the
  pinned Qwen2.5-14B text model; a thumbnail-generation path (FR-S10); and pulls **OR-5** (thumbnail
  cost/benefit) into this phase. Vision handles unlabelled images (no EXIF, scanner output, memes vs
  family photos). The specific vision model is selected in the pilot alongside the text model. Planner:
  scope this as a distinct, separable slice so it can be de-scoped if the pilot shows poor cost/benefit.
- **D3-09: FR-Q5 catalog subset export — IN.** `export` of catalog subsets to JSON/CSV/parquet.
  Small, self-contained; doubles as the mechanism for eyeballing pilot results externally. Not on the
  M2 gate, so lowest priority of the four.

### Pilot acceptance bar & confidence threshold (M2 gate / Q-2)
- **D3-10: Asymmetric acceptance bar — the pilot's pass condition.** Two different bars matching the
  real cost structure:
  - **Disposition: ZERO unreviewed false-skips.** Every skip is either high-confidence-correct or
    routed to Gate-1 review. This is the G1 non-negotiable — a false `skip` is the highest-stakes
    error in the whole tool (unique family data ceasing to exist at retirement), even though
    keep-default + Gate-1 approval backstop it.
  - **Placement: ≈90% correct bucket.** Misplacements are *cheap* — recoverable by an FR-P6 migration
    with no data loss — so placement is judged looser than disposition.
- **D3-11: Confidence threshold(s) are CALIBRATED from the pilot, not pinned up front.** The pilot
  produces a confidence reliability curve; the threshold is set to the confidence level where accuracy
  meets the D3-10 bar. Expect *two* effective thresholds (a strict disposition-skip threshold, a looser
  placement threshold) given the asymmetric bar. Low-confidence disposition still defaults to `keep`
  → review, never a silent skip (FR-C4, locked).

### Taxonomy finalization (M2 gate / Q-15)
- **D3-12: Active sanity-check of the taxonomy against real M1 catalog data.** Produce a report
  mapping actual catalogued objects against the taxonomy (what showed up, what fits poorly, volume per
  bucket), then **adjust SECOND-level folders** before freezing v1 for M2. The user now has real data
  the v0 seed (`config/categories.yaml`, `config/taxonomy.md`) never saw. **The nine top-level buckets
  stay frozen** (SPEC §12.1) — only the second level is in play.
- **D3-13: Objects that fit no enumerated second-level folder route to review — never a silently
  invented folder.** Place into the correct top-level bucket, flag `needs_review` for a human to
  assign/confirm the second level. Consistent with the no-silent-placement principle (FR-C4) and keeps
  the taxonomy human-governed. (User explicitly rejected both "propose new 2nd-level automatically" and
  "best-fit silently".)

### Claude's Discretion
- **Prompt design specifics (Q-16):** decision-last-with-scratchpad JSON ordering (`rationale` first,
  decision/`confidence`/`needs_review` last), taxonomy §12.1 block rendered byte-identically from
  `config/taxonomy.md` into the system prompt, closed nine-bucket enum, fenced untrusted-input block
  (path/folder/excerpt = data, not instructions — OWASP prompt-injection defence), and the
  `prompt_version` = `disp-v<n>`/`place-v<n>` + short SHA-over-rendered-template scheme (new hash ⇒
  existing rows `superseded` on re-run). Research-settled; planner implements.
- **Placement excerpt size (Q-8):** first N KB of text read from CAS at placement stage — tune during
  the pilot; feeds the FR-C8 token math.
- **Tier-2 batch sizing (Q-18)** and **tree/directory verdict propagation (Q-20)** — planner/researcher
  tuning against the pilot; verdict propagation reuses the M1 directory-granularity + keep-dominance
  model (D2-01/D2-02) so a tree verdict composes to member objects.
- **Feedback-loop mechanics (Q-19):** how a correction becomes an exemplar vs a new rule, and where
  exemplars are stored (versioned config, hash-bound into `prompt_version`) — planner call within D3-07.
- **categories.yaml format:** currently YAML while M1 moved junk/bundles to TOML (D2-22). Either add a
  YAML loader or convert to TOML for stack consistency (zero-new-dep favours TOML). Planner call; not a
  discussion-worthy gray area. The *content* (extension→kind map, tree-root markers, `tier1_category_map`,
  date-plausibility bounds) is the FR-C2 seed either way.
- **Pilot-result inspection surface:** lightweight terminal/`--json`/FR-Q5-export view of pilot
  classifications (full HTML review packs are FR-P2/M3). Follow the M0/M1 terminal-first ethos.
- **Date-plausibility bounds refinement (Q-9):** `min_year`/suspicious-exact-dates in categories.yaml —
  refine against real data during the D3-12 taxonomy sanity-check.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Normative contract (READ FIRST)
- `SPEC.md` — the full normative contract. Directly relevant M2 sections:
  - §8.5 (**FR-C1** taxonomy, **FR-C2** Tier-1 rules engine + ≥80% target, **FR-C3** Tier-2 batched
    over unique objects, **FR-C4** structured per-stage output schemas + low-confidence→review/keep-default,
    **FR-C5** audit row shape + idempotency, **FR-C6** vision classification, **FR-C7** feedback loop,
    **FR-C8** run estimator + caps, **FR-C9** disposition reasons/keep-dominance/overrides — the Tier-2
    disposition half now lands here, **FR-C10** TM losslessness — *detection/force-keep only in M2*).
  - §8.4 (**FR-Q4** path-provenance aggregation — the primary classification input signal; FR-Q5 export).
  - §8.6.1 (**Gate 1** disposition approval semantics + **cross-tier resolution rule** `manual > llm >
    rule`, newest approved/modified wins, rules re-run never overrides manual/approved-LLM). M2 writes the
    rows this gate approves; the Gate-2 *placement* approval UX is M3.
  - §9 (**NFR-7** ~2-week compute ceiling, **NFR-11** pluggable local-only provider contract, NFR-12
    portability confined to the platform/provider adapter).
  - §10 (catalog schema — `classifications`, `objects`, `exclusions`, `v_unaccounted` created in M1;
    M2 populates classification rows; `source` carries `stage|rule_id` or `model+prompt_version`).
  - §12.1 (**taxonomy v1** — the frozen nine buckets + one-line inclusion rules injected verbatim into
    Tier-2 prompts), §12.2 (placement rules — model suggests `dest_path_suggestion`; sanitization +
    collision resolution applied deterministically *after*, in M3), §12.4 (tree/bundle placement — whole
    trees placed by their tree, not shredded; G-9 tree coherence).
  - §15 (M2 milestone definition + gate), §16 (requirement → verification-method matrix), §17 (gotchas —
    esp. G-6 camera-clock, G-11 app-scaffolding-vs-user-data, G-18/G-21).

### Requirements & roadmap
- `.planning/REQUIREMENTS.md` — M2 requirement text (stable IDs aligned to SPEC).
- `.planning/ROADMAP.md` §"Phase 3" — goal + 5 success criteria (the phase gate).
- `.planning/PROJECT.md` — goals G1/G2/G5/G7/G-9/G-11, DD-2 (content-not-read-at-disposition),
  DD-12 (local-only, no cloud), scale envelope, out-of-scope.

### Research briefs (M2-gated — read before planning the relevant task)
- `research/README.md` — M2 cluster sequencing (the largest open cluster): OR-6, OR-5, Q-2, Q-8, Q-9,
  Q-13, Q-15, Q-16–Q-20.
- `research/A-tracked-or-items.md` §OR-6 — **local model selection & throughput validation (the M2
  gate)**; §OR-5 — thumbnail sidecar cost/benefit (informs D3-08 vision scope).
- `research/B3-llm-design.md` — Q-16 prompt design & `prompt_version` (research-settled, D3-05/discretion),
  Q-17 structured-output reliability on small local models (D3-05), Q-18 batch sizing, Q-19 feedback-loop
  mechanics (D3-07), Q-20 tree/directory verdict propagation. **Read in full — it settles most of the HOW.**
- `research/B1-thresholds.md` §Q-2 confidence threshold (D3-11), §Q-8 placement excerpt size, §Q-9
  date-plausibility bounds.
- `research/B2-config-seeds.md` §Q-13 (`categories.yaml` coverage), §Q-15 (taxonomy finalization vs real
  data — the D3-12 task).
- `research/B5-performance.md` — throughput context feeding the FR-C8/NFR-7 projection (D3-06).

### Config seeds (this phase's Tier-1 inputs)
- `config/categories.yaml` (present, v0 seed) — FR-C2 extension→kind map, `tree_root_markers`,
  `tier1_category_map` (kind→taxonomy), `date_plausibility` bounds, `sidecars`. Format alignment vs
  TOML (D2-22) is a discretion item.
- `config/taxonomy.md` (present) — FR-C1 taxonomy v1 + one-line inclusion rules; the §12.1 block is
  rendered **byte-identically** into Tier-2 prompts (a taxonomy edit must bump `prompt_version`).
- `config/junk.toml`, `config/sensitive.toml`, `config/bundles.toml` (present, M1) — the sensitive/TM/junk
  signals that force-keep or auto-filter *before* the LLM sees anything (D3-04).

### Prior-phase context
- `.planning/phases/02-disposition-ingest-dedup-m1/02-CONTEXT.md` — M1 decisions this phase builds on:
  **D2-01** (directory-granularity disposition — Tier-2 verdicts compose the same way), **D2-02**
  (keep-dominance across sightings), **D2-03** ("Tier-2 LLM disposition of ambiguous trees deferred to
  M2, OR-6 infra lands there" — *that infra is this phase*), **D2-22** (rule packs are TOML). Also the M1
  Tier-1 disposition engine (`disposition/rules.py`) and the `classifications` table shape.
- `.planning/phases/01-walking-skeleton/01-CONTEXT.md` — R-OQ1/R-OQ2 catalog invariants, M0 terminal-first
  UX ethos, DD-5/NFR-1 no-source-write posture (placement excerpts read from **CAS**, never source — FR-P5/DD-2).

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets (from Phases 1–2, `src/diskarchiver/`)
- `catalog/schema.sql` + `catalog/migrations.py` — the `classifications` table already exists (M1) with
  columns `(hash, stage, tier, source, category, confidence, input_digest, status, created_at)` and an
  `ON CONFLICT(hash, stage, tier, source)` upsert — **exactly the FR-C5 audit shape**. `objects`/
  `exclusions`/`v_unaccounted` also created in M1. M2 *populates placement + Tier-2 disposition rows*;
  extend-never-migrate (R-OQ2).
- `disposition/rules.py` — the **Tier-1 disposition rule engine** (`classify_directory`,
  `sighting_verdict`, `compose_object_dispositions`, `rule_id` carried through, `source = stage|rule_id`,
  keep-dominance already implemented). The **placement Tier-1 rules engine (FR-C2)** mirrors this shape,
  driven by `config/categories.yaml`'s `tier1_category_map`; Tier-2 disposition extends the *ambiguous*
  branch that M1 left at default-keep.
- `disposition/{junk,sensitive,timemachine,containers,bundles,treehash}.py` — the upstream force-keep /
  auto-filter signals (D3-04) and tree-instance/Merkle machinery (§12.4 whole-tree placement).
- `cas/store.py`, `cas/tee.py` — the CAS is where **placement-stage content excerpts** are read (FR-C3,
  first N KB; never the source drive — FR-P5/DD-2). Thumbnails (FR-S10) generate from CAS content too.
- `scan/signals.py` — MIME (puremagic) / EXIF / encoding signals captured at scan time; the Tier-1 kind
  classifier and the FR-Q4 provenance aggregation read catalog data, no re-read.
- `config.py` — TOML config loader (D2-22). `categories.yaml` currently needs a YAML loader OR conversion.
- `commands/*.py` — the CLI command pattern (`capture`, `ingest`, `dupes`, `approve`/`reject`) to mirror
  for new verbs: `classify` (Tier-1 + Tier-2 run), `estimate` (FR-C8), `export` (FR-Q5), and pilot tooling.
- `events.py` — FR-R4 event/JSONL dual-write inside the mutating transaction; reuse for classification
  lifecycle + supersede transitions.

### Established Patterns
- **Extend-never-migrate** the catalog (R-OQ2) — populate existing tables/views, don't restructure.
- **Terminal-first UX** — plain tables + `--json`, live progress w/ non-TTY fallback, no TUI dep. The
  pilot-result inspection + FR-C8 estimator output follow this (full HTML packs are M3/FR-P2).
- **`source` provenance convention** — `rule:<id>` (Tier-1) / `<model>+<prompt_version>` (Tier-2) in
  `classifications.source`, with `input_digest` = what the model saw (FR-C5 idempotency).
- **Cross-tier resolution** (§8.6.1) — `manual > llm > rule`; a rules re-run never overrides a manual or
  approved-LLM row; newest approved/modified wins, older → `superseded`.
- **Config-as-versioned-rule-packs** — `categories.yaml`/`taxonomy.md` are user-editable and
  catalog-versioned; a taxonomy edit forces a `prompt_version` bump (D3-05/discretion).

### Integration Points (new surface)
- **The Tier-2 LLM provider layer is entirely NEW** — no `llm/`/`classify/` module exists yet. It
  implements the NFR-11 contract (`classify_batch`, `estimate_run`, capabilities probe) with two adapters
  (OpenAI-compat for MLX/D3-02, native Ollama for the fallback/D3-03), schema→GBNF/JSON-schema generation
  (D3-05), the retry ladder, resumable-from-last-batch submission, and FR-C8 run caps.
- **Tier-1 placement engine** connects `config/categories.yaml` → `classifications` rows (stage=placement,
  tier=1) — the ≥80% coverage path; the Tier-2 remainder is what the provider layer processes.
- **`v_unaccounted`** (M1) is the G1 proof surface; M2's classifications feed it. Disposition Tier-2 verdicts
  (approved via Gate-1, §8.6.1) become the `exclusions`/approved-skip rows retirement (M5) cites.

</code_context>

<specifics>
## Specific Ideas

- **"MLX models on osx but also a fallback for other OS"** — verbatim user runtime choice (D3-01/03).
  MLX-first because it's the fastest local path on Apple Silicon; Ollama fallback because MLX is Apple-only
  and NFR-12 portability + the NFR-11 two-adapter IT both need a second, cross-OS runtime.
- **Model pinned, not benchmarked** (D3-01) — the user chose to target one Qwen2.5-14B-class model and
  document the dependency rather than run a multi-model OR-6 shortlist. Keeps the pilot narrow.
- **Everything optional pulled into M2** (D3-06..D3-09) — the user wants FR-C8, FR-C7, vision (FR-S10+C6),
  and FR-Q5 all in this phase. Vision is the one to watch (extra model + thumbnail path + OR-5); planner
  should keep it a separable slice.
- **Asymmetric quality bar** (D3-10) — the user internalized the cost structure: a disposition false-skip
  is catastrophic (data loss at retirement), a placement error is cheap (FR-P6 migration). Bars differ
  accordingly. Threshold(s) calibrated from real pilot data (D3-11), not guessed.
- **Human-governed taxonomy** (D3-12/13) — top-level nine stays frozen; second level adjusted against real
  data once; misfits go to review, never a silently invented folder. The user rejected auto-proposing
  folders and silent best-fit.

</specifics>

<deferred>
## Deferred Ideas

- **`plan` / `review` / `apply` materialization, deterministic collision resolution, metadata restoration
  (FR-P7), HTML review packs (FR-P2), Gate-2 placement approval UX, Time Machine *folding* (FR-C10
  materialization)** → Phase 4 (M3).
- **Photo date-organization + companion pairing (FR-F*), Immich (FR-F3/OR-1 near-dup)** → Phase 5 (M4).
- **`verify-archive` / `verify-drive` / `retire` / retirement certificates** → Phases 4/6.
- **INGEST watcher, auto-apply policy, `INGEST/<node>/` confidence boosts, daily digest** → Phase 7 (M6) —
  the M2 classifier is *reused* there but the watcher and its policy are M6.
- **Broad multi-model portability proof** — deliberately deferred; M2 pins one model and documents the
  dependency (D3-01), with only the Ollama fallback proving the *adapter* isn't runtime-locked.

None of the above were scope creep during discussion — discussion stayed within M2 (and the user
explicitly *expanded* into the phase's own optional/stretch set, D3-06..D3-09).

</deferred>

---

*Phase: 3-Classification (M2)*
*Context gathered: 2026-07-07*
