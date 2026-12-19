# Manuscript v1.28.1: reproduction and release status

**Scope:** encounter-selection methodology in the Research Network, with stroke neuroimaging as the empirical case study. The Diamond results are archival temporal-window context. NIS is not part of the current manuscript. No new source scan, cohort construction or Diamond/NIS rerun is required by this verification workflow. S6/S7 reproduce only the existing gain models from frozen checkpoints.

**Status (2026-12-18):** Authorized workstation run at `7205512c21d6621ee95afd0067c520b5d1c55991` passed the two no-Word synthetic tests and all frozen-report stage/reconciliation checks. All 15 canonical display-table fingerprints matched the independently computed v1.28 Word reference, including the archival S27 arithmetic. All five figures rendered; PNG hashes differed from the manuscript-embedded images. Visual comparison of all five plots passed. The four unchanged workstation PNGs were verified against their reported hashes and embedded directly in the clean v1.28.1 files. The improved S1 layout was supplied as a 2048 × 802 WebP upload and decoded to PNG without further pixel changes; its original workstation PNG hash was not available for comparison. The public release safety gate remains blocked. The original manuscript and supplement are controlled deliverables, not Git inputs for redistribution.

**Technical audit update (2026-12-18):** the investigator reported a successful authorized workstation run at `065e54a0053cebe94261517991bfaa752fa935ae`: 4 targeted tests and 860 full-suite tests passed (16 nonfatal warnings in the full suite). All 14 remaining display-table fingerprints matched an independently computed Word reference from clean v1.28.1. S2 remains a semantic implementation crosswalk. All five figures have been reproduced and visually reviewed, subject to the S1 image-format qualification above. The local history-free candidate passed the tracked-file gate (305 paths, zero flagged; 304 allowlisted committed files). This does not clear the current public repository, candidate content or dependencies, historical exposure, or data release rights.

## Current workflow

Run from the root of an authorized clone on `analysis-rebuild-phase1-audit`. Use the existing approved virtual environment (Python 3.11 or later). Place the two **clean** v1.28 Word documents at accessible local paths outside Git. Do not copy the documents, reports, images, or private receipts into a public repository.

```bash
source .venv/bin/activate
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m pytest -q tests/test_reproduce_manuscript_v128.py
python scripts/reproduce_manuscript_v128.py \
  --manuscript "/absolute/path/Young_Stroke_Manuscript_v1.28.docx" \
  --supplement "/absolute/path/Young_Stroke_Supplement_v1.28.docx" \
  --out results/phase1/full_reconstruction_private/manuscript_v128_reproduction_LOCAL_ONLY \
  --acknowledge I_CONFIRM_INTERNAL_REVIEW_ONLY
```

The output directory must not exist. Choose a different new directory for subsequent runs. The script reads **only** the frozen JSON aggregate reports under the private results root and the two clean Word documents. It checks report stage and reconciliation flags, numerator/denominator arithmetic, printed rounding, model labels and supported intervals. It intentionally fails on mismatches. It writes five figure PNGs, PDFs where the original renderer supports them, the original Figure 2 SVG, private hashes and a package/environment receipt. It compares regenerated PNGs to the actual Word-embedded figures. Byte/pixel mismatches may reflect library or font versions; they require visual review, not silent acceptance. It does not print numeric study values. Return only the status lines from the terminal, not the private receipt or source reports.

The runtime dependencies are in `requirements.txt`. The receipt records actual versions of the numerical/rendering packages and a private `pip freeze --all` inventory. Version ranges in requirements are not an exact lock; do not install or upgrade dependencies in the working analysis environment simply to match a new release. An exact environment specification will be finalized from the approved local run.

## Workstation without Word files

Use `scripts/reproduce_v128_from_frozen.py` when the clean Word documents are held elsewhere. It constructs display tables from frozen aggregate reports, renders the current five figures (the fifth requires the four already archived Diamond counts from S27), and prints canonical display-table fingerprints and PNG hashes. Compare these with fingerprints independently generated from the clean manuscript using `document_rows()` and `print_fingerprints()` in that module. A matching fingerprint verifies the rounded table cells and row labels, not model validity or undisplayed precision. A differing fingerprint requires reconciliation before publication. Keep the output directory private; do not transfer figures or source reports without applicable disclosure review. No archived counts are embedded in this script. No data extraction or model fits are executed.

Run `python scripts/reproduce_v128_from_frozen.py --help` for the options. This route supports the existing Python 3.9 workstation environment and does not require copying the Word documents.

## Verification receipt (scope-limited)

- Workstation: existing Python 3.9 virtual environment. Two targeted tests passed, 14 non-fatal Matplotlib/Pyparsing deprecation warnings.
- Exact display-cell fingerprint matches: Table 1, Table 2, S4, S8A, S8B, S14, S18, S19, S20, S21, S22, S23, S25, S26 and S27. S27 reflects supplied historical counts, not a rerun or independent source verification.
- Generated PNGs: Figures 1, 2, 3, S1 and S2. Each differs at byte level from its corresponding embedded image. Different renderer or font versions are plausible but not verified. Visual review completed for labels, markers, axes, intervals and clipping; all five replacements appear in the controlled v1.28.1 Word documents. The improved S1 layout is generated by the publication option in the current renderer.
- No fresh extraction, model fitting or Diamond/NIS rerun. No private reports, hashes or figure outputs were committed. The additional table checks below have since passed. Full prose verification, exact environment inventory, individual investigator declarations and governance approval remain separate.

## Current figure map

| Manuscript label | Authoritative source | Current renderer |
|---|---|---|
| Figure 1 | Step68 four-rule counts, cross-checked against Step91 and Table 1; structural rule matrix | `figures_manuscript_v128.py` |
| Figure 2 | Step88 any-code adjusted reports, reconciled against Table 2 and S8A | `step90_figure2_demographic_contrasts_v2.py` |
| Figure 3 | Step99 restriction/model bootstrap with Step98 target sizes; S18/S19 compared at displayed precision | `figures_manuscript_v128.py` |
| Figure S1 | Step68 modality P-group counts and S4 | `step86_figure1_from_frozen.py` |
| Figure S2 | Step102 time-window aggregates and S25; archived Diamond S27 table | `figures_manuscript_v128.py` |

The v1.28 renderer uses reconciled display precision for Figures 1, 3, and S2. This preserves the published figure geometry. The wrapper adds upstream frozen-report reconciliation rather than treating Word as independent evidence. Historical Diamond counts and percentages are checked for arithmetic only. Without a frozen archived source separate from the manuscript table, the Diamond panel cannot pass independent source verification. Do not recalculate Diamond or NIS.

## Table provenance and scope

| Tables | Source or planned check | This entry point |
|---|---|---|
| Main 1 | Step68 and Step91; counts, Wilson CIs and gains | Checks |
| Main 2 | Step88 paired adjusted any-code values | Checks |
| S1–S2 | Fixed CPT14 code list and encounter definition crosswalk | S1 fingerprint matched; S2 semantic implementation review |
| S3 | Step78 endpoint sensitivity; Step68 crude reconciliation; Step87 standardization sensitivity | Matched |
| S4 | Step68 counts, displayed proportions and overall Wilson intervals | Checks |
| S5–S7 | Step82 baseline and reproduced Step83 grouped gain models | Matched |
| S8 A/B | Step88 any and advanced outcomes and paired change | Checks |
| S9–S13 | Steps82/93/94 frozen cohort, demographic, linkage and attribution reports | Matched |
| S14 | Step91 all three model samples, rule-specific and paired estimates, withheld statuses | Checks |
| S15–S17 | Steps92/95 restriction, decomposition and interaction outputs | Matched |
| S18 | Step97 crude and Step99 adjusted change, all displayed restriction rows | Checks |
| S19 | Step99 all displayed model × target rows; Step98 target sizes | Checks |
| S20 | Step100 brain, vascular and paired differences | Checks |
| S21–S23 | Step101D vocabulary capture, adjusted differences, reperfusion subgroups | Checks |
| S24 | Step101B/C codebook and bound release/extraction receipt | Matched |
| S25–S26 | Step102 restricted temporal windows and adjusted paired estimates | Checks |
| S27 | Archived Diamond table; numerator/percentage arithmetic | Arithmetic only |

This is a scoped validator, not a claim that every numerical sentence, all supplemental tables, or all data lineage has been independently reproduced. The displayed table audit is complete within its stated scope; governance, author approval and independent clinical validity remain separate.

## Repository organization and governance

Use this document and the wrapper as the current manuscript entry point. Older scripts and stage documents remain historical implementation records. Do not delete or move them while dependent analyses or provenance references may use them. The current scientific code is on `analysis-rebuild-phase1-audit`; `master` remains the historical default. The prior release audit documents the draft PR and five blocked legacy paths. See [Publication release audit](PUBLICATION_RELEASE_AUDIT_2026-11-02.md).

1. Promptly seek institutional data-steward guidance for the public legacy derived patient-level file and output-bearing notebook, historical aggregates, and historical Git exposure. Consider containment in coordination with authorized repository administrators. Do not download or redistribute the flagged data for this audit.
2. Preserve an authorized research archive, prepare a reviewed code-only publication snapshot, and address history and caches through an approved disposition. Ignoring or deleting files at HEAD does not erase history. A fresh code-only repository may be preferable to rewriting existing research history.
3. Frozen-report display reconciliation and figure visual verification are complete within scope. Record the exact environment inventory; keep private inputs and outputs private.
4. After author/institutional review and verified release-gate success, consolidate the active implementation onto the intended default branch and tag the approved publication version. Do not merge the draft PR, remove branches, change visibility or force-push without explicit approval and an agreed remediation plan.

No new data extraction or new scientific analysis was initiated; existing Step83 gain models were reproduced on frozen checkpoints.

## v1.28.1 document packaging

The controlled clean and tracked Word documents replace only the five figure drawings. Text, citation fields and table XML were reconciled with the clean v1.28 files without changes. Accepting the tracked drawings restores the new figure payloads; rejecting restores the v1.28 payloads. All four documents were rendered and the changed figure pages inspected. The tracked copies show original and replacement plots and may have additional pages. The approved-workstation original PNG/PDF should be used for standalone publication figures, particularly S1. No study data, private figures or fingerprints are included in Git. The subsequent audit below resolves the remaining display-table checks within scope, not declarations or data governance.

## Remaining v1.28.1 table and code release audit (2026-12-18)

The remaining display-table validator `scripts/audit_v1281_remaining_tables.py` reconstructs canonical cells from prior private reports. Use its `--supplement` mode on the computer with Word and the default frozen-report mode on the approved workstation. The two fingerprints must match for each table before recording a pass. No manuscript counts or fingerprints are committed. S1 exact CPT14 membership/modality was reviewed against Step62. S2 four-rule definitions were reviewed against Step63 reciprocal date-compatible linking and Step68/91 rule masks; this is implementation concordance, not independently confirmed clinical episodes. S1 historical annual CPT title/validity review remains separate.

| Table | Frozen evidence |
|---|---|
| S3 | Step78 endpoint sensitivity CSV (including common year × ambiguity estimates); crude counts independently compared with Step68 |
| S5, S9, S10 | Step82 flow/baseline JSON, independently rebuilt via Step83 disclosure policy, not a public disclosure authorization |
| S6, S7 | Archived Step83 terminal report, or explicit reproduction of the *same* grouped-binomial models on frozen Step62/63/68 checkpoints (no ZIP scan). Sex direction reversed from original male-minus-female report to manuscript female-minus-male, including CI endpoints |
| S11, S13 | Step93 linkage and mutually exclusive modality partitions, reconciled with Step91 |
| S12 | Step94 exact gain attribution aggregate; overlapping category counts, reconciled to Step93 gains |
| S15, S17 | Step95 nested bootstrap decomposition and exploratory point-estimate interaction |
| S16 | Step92 restriction-specific point estimates |
| S24 | Step101B exact code role and effective-period audit bound by digest to Step101C extraction receipt |

Status: all 14 workstation fingerprints matched the independently calculated clean v1.28.1 Word references. S12 reports selected overlapping categories, not exhaustive categories; all displayed keys were required and counts were checked against the gain denominator. The targeted tests passed. The archived Diamond S27 remains arithmetic-only; no Diamond/NIS reruns. The remaining table validator does not independently reproduce every bootstrap draw or verify every prose statement.

```bash
python -m pytest -q tests/test_audit_v1281_remaining_tables.py tests/test_prepare_v1281_code_candidate.py
python scripts/audit_v1281_remaining_tables.py --reproduce-existing-gain-models \
  --acknowledge I_CONFIRM_INTERNAL_REVIEW_ONLY
```

If the original Step83 terminal output is saved inside the approved private results root, replace the reproduction option with `--gain-transcript /absolute/private/path` instead. With neither option, S6/S7 are pending. No new analyses, raw extraction or new cohort are required; existing gain-model reproduction reads frozen checkpoints only. Return fingerprints/status only.

### Local code candidate, not publication clearance

Live metadata at the start of this audit showed a public repository, historical default branch master and one draft, unmerged PR #1. Both branches remain necessary. The prior release audit documents five flagged historical files; no clinical binary or notebook contents were retrieved. Request prompt data-steward guidance for historical/public exposure and appropriate containment. Do not publish, merge, delete branches, change visibility or rewrite history solely because the staged tree passes the filename gate.

```bash
python scripts/prepare_v1281_code_candidate.py \
  --out "results/phase1/full_reconstruction_private/v1281_code_candidate_$(git rev-parse --short HEAD)_LOCAL_ONLY" \
  --acknowledge I_CONFIRM_INTERNAL_REVIEW_ONLY
```

This creates a history-free, private staged candidate of allowlisted committed code and text documentation, excluding all datasets, notebooks, results, archive files, images, CSV/JSON resources and workflow configuration. It runs the tracked-file gate on that candidate. This is not a released or fully tested code repository: text, hardcoded data, reference resource rights and test dependencies need review. The full original-clone suite passed (860 tests) using `python -m pytest -q tests`. The filename gate passed on the locally staged candidate, but that candidate has not independently passed the complete suite. Restore only reviewed required resources and test the final approved candidate before a fresh public code-only repository is created. Institutional clearance for the existing historical repository, Diamond aggregates, manuscript disclosures and author declarations must be documented separately. No branch changes or public release from this audit.
