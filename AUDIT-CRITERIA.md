# `AUDIT-CRITERIA.md` — SAAF Living Map

> The README says *what the Living Map does and how to run it*; this document says *what it must be judged against as an auditee* — its control objectives, testable acceptance criteria, and known limits.
>
> SAAF standard 3 (A2 — Audit Criteria & Controls), following `docs/conventions/audit-criteria-template.md` in SAAF-Project. The Living Map is a shared service, not an audit agent: it makes no audit judgements, but it publishes claims about other agents (mapped, confirmed, mandate declared), so those claims must hold up.

---

## Metadata

| Field | Value |
|---|---|
| **Service** | SAAF Living Map |
| **Repository** | https://github.com/SAAF-Project/saaf-living-map |
| **Live map** | https://saaf-project.github.io/saaf-living-map/ |
| **Maintainer(s)** | Tony Barratt (@TonyBarratt100) |
| **Last reviewed** | 2026-11-29 technical/offline integration; maintainer acceptance pending |
| **Status** | Draft with scoped version-bound test evidence |

## 1. What the service does

The Living Map collects one manifest per SAAF agent repository and renders them as a public map. A scheduled GitHub Action (cron at minutes 17, 37 and 57 of every hour; GitHub may delay or skip scheduled runs, and it can be run by hand) reads `repos.txt`, fetches each repository's own `agent.yaml`, or falls back to a seed manifest in `manifests/` drafted from the portal, checks every manifest against plain rules, and writes `map.json`, which `index.html` renders. There is **no LLM anywhere in the pipeline**: `scripts/build_map.py` is deterministic Python, and the page only reads `map.json`.

What it claims about each agent: its island and maturity (the portal's ids), its dependencies, whether it is **confirmed** (a manifest value or source default; not verified owner acceptance) and whether it **has a mandate** that passes every check. `map.json` is public; manifests may come from private repositories.

## 2. Control objectives & framework mapping (6)

| Control objective | Framework + clause/area | Why relevant |
|---|---|---|
| **CO-1 — The public map carries only allowlisted fields.** Anything else a manifest declares, including the mandate and any `owners`, is checked but never published — not even inside an error message. | GDPR Art. 5(1)(c) (data minimisation) / ISO 27001 A.5.12 (classification of information) | Manifests come from private repositories; `map.json` and the build log are public. Publishing more than the allowlist would leak private mandate content or personal data. |
| **CO-2 — Agent status is never overstated or misattributed.** A seed defaults to unconfirmed and a repository manifest defaults to confirmed. An explicit boolean overrides either default. The confirmation flag records a manifest value or a default. `has_mandate` is true only when the mandate passes every check; an entry always belongs to the repository it was read from; a seed shown because the repository could not be read says so. | IIA Standards (sufficiency and reliability of information) / COSO 2013 Principle 13 (relevant, quality information) | Readers use the map to decide which agents to trust and reuse. A badge that isn't earned, or a status shown under the wrong name, gives false assurance. |
| **CO-3 — A declared mandate is checked for completeness.** It must forbid `change_own_config`, list trusted inputs, give a rationale per forbidden action, name an evidence policy and a human approval step, and (from Ready onward) a maximum runtime. | EU AI Act Art. 14 (human oversight) / OWASP LLM Top 10 — LLM06 Excessive Agency | The mandate is the agent's declared boundary. A mandate without approval steps or reasons is a boundary in name only. |
| **CO-4 — Island and maturity use only the portal's vocabulary.** Unknown ids, old labels and plan-only stages are flagged, not silently accepted. | COBIT BAI10 (configuration management) | The map and the portal must describe the same thing in the same terms; drift between them breaks the shared picture of SAAF. |
| **CO-5 — Bad input or a broken source cannot silently degrade the map.** Invalid or hostile manifests become warnings on that agent; when too many repositories cannot be read, the build fails and keeps the last good map. | ISO 27001 A.8.28 (secure coding) / COBIT DSS01 (operations) | Any repository owner can write a manifest, and the build depends on a token and on GitHub being reachable. Failures must be visible, not absorbed. |
| **CO-6 — Pull requests that change the agent manifests are inspected by Customs, and changes to the Customs setup are visible to the reviewer.** `.github/workflows/customs.yml` runs Customs v1.2.0 (the reusable workflow, pinned to a commit SHA) on every pull request. Besides Customs' default prompt and agent-configuration files, `customs.toml` adds the seed manifests (`manifests/*.yaml`) and `agent.example.yaml`, and approves `saaf-project.github.io` as a destination; Customs reads `customs.toml` from the base branch, so a pull request cannot change the rules that apply to itself. `allow-empty` is on, so a pull request that changes no file Customs inspects reports NOTHING INSPECTED and passes, instead of NOT ASSESSED and failing. The check is **report-only**: it is not required, because requiring it through branch protection on `main` would block `living-map-bot`, which pushes `map.json`; it can be required once a ruleset with the bot on its bypass list exists. A pull request that changes the Customs setup (`customs.toml`, `.customs-allowlist.toml`, `.github/CODEOWNERS`, or anything under `.github/workflows/`) is flagged as CUS-G1, and `.github/CODEOWNERS` names a code owner for `customs.toml`, `.customs-allowlist.toml` and `.github/workflows/`. | OWASP LLM Top 10 — LLM01 Prompt Injection / ISO 27001 A.8.32 (change management) | Manifests are written by repository owners and read by agents and people. While the check is report-only it informs the reviewer but blocks nothing, so a weakened Customs setup must at least be visible in the pull request and owned by a named person. |

## 3. Acceptance criteria (testable, pass/fail)

**CO-1**
- Given a manifest with fields outside the allowlist (e.g. `owner_email`, `internal_notes`), the published entry contains none of them, and only their count appears in the build log as dropped.
- Given a manifest with a valid mandate, the published entry contains no `mandate` key, only `has_mandate: true`, and the mandate is not reported as dropped.
- Warnings published in `map.json` count mandate items but never name them.
- Given a manifest that is not valid YAML, the published warning gives only the line number; no text from the manifest appears in `map.json`.

**CO-2**
- Given a missing or null `confirmed` field, the entry is `false` for a seed and `true` for a repository manifest. An explicit boolean is retained for either source. The builder derives `confirmation_basis` from the exact source and its boolean declaration. The UI shows the value and basis separately. Older entries can lack the basis or source revision. The builder omits this basis when the repository manifest cannot also be observed publicly.
- Given any other `confirmed` value, the source default applies and a warning is added.
- Given a mandate that fails any check, `has_mandate` is `false`.
- Given a manifest whose `repo` field names another repository, the entry keeps the repository it was read from, with a warning.
- Given a repository whose `agent.yaml` cannot be read (an HTTP error other than 404, or a network error), its entry shows the seed with a warning saying so; a repository with no `agent.yaml` gets no such warning.
- Given a public manifest or a checked-in seed, its published entry carries `source_sha`, the git blob id of the text the build read (also for an invalid manifest), and `read_at`, the start of the current uninterrupted appearance of that source hash in the map for this repository. A manifest cannot set either field.
- When a token is in use, repository manifests whose exact contents cannot also be read without credentials omit both provenance fields, including invalid manifests. Consecutive builds keep the same `read_at` for the same source hash. When the displayed version changes and later returns, its hash is the same as before and its time is set by the recovery build. When the rendered contents stay the same, `map.json` is byte-for-byte unchanged.

**CO-3**
- The shipped `agent.example.yaml` produces no warnings.
- Given a Ready (or later) agent without `max_runtime_minutes`, a warning is raised.
- Given a mandate missing trusted inputs, an evidence policy, a human approval step, a rationale for a forbidden action, or the `change_own_config` prohibition, a warning names the gap (by count, not content).

**CO-4**
- Island and maturity accept exactly the portal's ids and keys.
- Old display labels and the plan stages `draft-plan` / `final-plan` are flagged.
- Every seed manifest in `manifests/` uses the vocabulary.

**CO-5**
- Given a manifest that is not valid YAML, or not a mapping, or with a field of the wrong type, that agent is listed as `invalid` or gets a warning, and the build still writes `map.json` for all others.
- Given a non-integer `open_slots`, the value becomes 0 with a warning and the build completes.
- Given the hostile manifests in `tests/test_hostile_manifests.py`, the build completes and nothing outside the allowlist reaches `map.json`.
- Given more unreadable repositories than `--max-read-errors` (default 2), the build exits with an error and leaves the existing `map.json` unchanged.

**CO-6**
- Given a pull request that changes a seed manifest in `manifests/` (or `agent.example.yaml`), Customs inspects that file and reports its result on the pull request.
- Given a pull request that changes no file Customs inspects (for example only Python or web files), the Customs run reports NOTHING INSPECTED and passes.
- The Customs check is not required for merging into `main`, and the workflow states why (the bot that pushes `map.json`) and what must exist before it can be (a ruleset with the bot on its bypass list).
- Given a pull request that changes `customs.toml`, `.customs-allowlist.toml`, `.github/CODEOWNERS` or a file under `.github/workflows/`, Customs reports CUS-G1 for that file.
- `.github/CODEOWNERS` names a code owner for `customs.toml`, `.customs-allowlist.toml` and `.github/workflows/`.

## 4. Good output / never do

| A correct output MUST contain | The service must NEVER |
|---|---|
| ✓ Only allowlisted fields per agent, including derived `confirmation_basis`, `warnings`, `confirmed` and `has_mandate` | ✕ Publish a mandate block, `owners`, any non-allowlisted field, or text quoted from a manifest |
| ✓ Record the explicit confirmation boolean or the source default. Keep the source and mandate result separate. | ✕ Present the confirmation flag as verified owner acceptance or as evidence of a valid mandate. |
| ✓ Each entry under the repository it was read from | ✕ Let a manifest present itself as another agent |
| ✓ A warning for every rule a manifest fails, and for every repository that could not be read | ✕ Fall back to a seed without saying so |
| ✓ An entry for every repository in `repos.txt` (mapped, unmapped or invalid) | ✕ Let one repository's manifest stop the build for the others |
| ✓ The same `map.json`, byte for byte, when nothing has changed | ✕ Publish a degraded map when the source is broken; keep the last good one instead |

## 5. Coverage gaps

Honest limits an auditor would reasonably expect this service to address, that it currently does not, or only partly does:

- **"Confirmed" records a manifest value or source default.** The map does not verify who supplied the manifest or whether the owner accepted the agent. Signed attestations by an independent reviewer would be the long-term answer.
- **Input limits.** Manifest size, YAML structure and free-text fields are not yet capped, and dependencies on untracked repositories add entries to the map.
- **Workflow hardening.** Job permissions and Action pins are included in this proposal; bot-commit review and branch protection remain separate work. Only main may run the publication job.
- **Token scope** for reading private repositories is not documented.
- **The seed generator** (`scripts/seed_from_portal.py`) does not yet validate portal data.
- **`plan` and `owners`** are proposed in `agent.example.yaml` but not read by the build yet.

Fixed during the 2026 hardening round: parser error text could reach the public map; a manifest's own `repo` field could override the repository it was read from; an unreadable repository fell back to its seed silently; a manifest field of the wrong type could stop the build for every repository.

## 6. Observability

**Logged/traced today:** the GitHub Actions log of each run: one line per repository (`+` repo or seed, with its warning count; `-` unmapped; `x` invalid; `~` count of dropped fields; `!` a repository that could not be read, with the HTTP status or "network error"), and the summary counts. On the map, an unreadable repository carries a warning saying its seed is shown instead. When more repositories than `--max-read-errors` cannot be read, the run fails (red) and `map.json` is left unchanged. `map.json` carries `generated_at` (when the content last changed) and a `summary` block. Every content change is a commit by `living-map-bot`.

**Missing:** no complete run manifest (each entry carries the hash of the manifest it was built from, `source_sha`, and when the map began showing that version continuously, `read_at`, but not why a source was chosen beyond `source_kind`); no alert beyond the failed run itself; Actions logs expire, so older runs cannot be reconstructed beyond the committed `map.json`.

## 7. Status / validation

| Acceptance criterion | Verified? | Evidence |
|---|---|---|
| CO-1 #1 (non-allowlisted fields and names not published) | Scoped pass | `test_unknown_fields_are_dropped_and_named` (internal API); `test_mixed_unknown_keys_do_not_crash_or_reach_build_logs` (public map/log) |
| CO-1 #2 (mandate never published, not reported as dropped) | ☑ | `test_mandate_is_never_published_nor_reported_as_dropped` |
| CO-1 #3 (warnings never name mandate items) | ☑ | `test_warnings_never_name_mandate_items` |
| CO-1 #4 (YAML errors never quote the manifest) | ☑ | `test_yaml_error_does_not_quote_the_manifest` |
| CO-2 #1 (source defaults, explicit overrides and separate display) | ☑ | `test_defaults_by_source`, `test_manifest_value_wins`, `test_repo_source_and_confirmation_are_separate`, `test_explanation_distinguishes_explicit_defaults_and_legacy_evidence`, `test_confirmation_basis_is_computed_from_source_and_never_taken_from_manifest` |
| CO-2 #2 (non-null, non-boolean confirmed flagged) | ☑ | `test_non_boolean_is_flagged_and_defaulted` |
| CO-2 #3 (failing mandate → has_mandate false) | ☑ | `test_failing_mandate_gives_has_mandate_false` |
| CO-2 #4 (manifest cannot claim another repo) | ☑ | `test_manifest_cannot_claim_another_repo`, `test_matching_repo_field_gives_no_warning` |
| CO-2 #5 (unreadable repo shown as seed, with warning) | ☑ | `test_unreadable_repo_shows_its_seed_with_a_warning`, `test_repo_without_agent_yaml_gets_no_read_warning` |
| CO-2 #6 (source_sha is the git blob id; read_at is set by the build) | ☑ | `test_it_is_the_id_git_gives_the_file`, `test_it_agrees_with_git_on_text_that_is_not_ascii`, `test_a_mapped_entry_carries_the_hash_of_the_text_it_was_built_from`, `test_so_does_an_invalid_one_so_a_reader_can_tell_which_version_was_refused`, `test_a_manifest_cannot_say_which_version_or_when_it_was_read` |
| CO-2 #7 (same text, same hashes, unchanged file) | ☑ | `test_an_unchanged_manifest_gives_an_unchanged_file_so_the_workflow_makes_no_commit`, `test_a_changed_manifest_gets_a_new_hash_and_a_new_time`, `test_the_first_build_after_this_change_stamps_every_agent_once`, `test_recovery_after_a_different_seed_restarts_read_at`, `test_private_repository_reads_omit_provenance`, `test_public_manifest_check_sends_no_credentials` |
| CO-3 #1 (example is clean) | ☑ | `test_example_is_clean` |
| CO-3 #2 (max runtime from Ready onward) | ☑ | `test_max_runtime_required_from_ready_onward` |
| CO-3 #3 (each mandate gap warned) | ☑ | `test_each_mandate_gap_gets_its_own_warning`, `test_all_mandate_gaps_together_are_each_warned` |
| CO-4 #1–#3 (portal vocabulary) | ☑ | `test_portal_ids_and_keys`, `test_old_labels_are_flagged`, `test_plan_stage_is_flagged`, `test_seeds_use_the_vocabulary` |
| CO-5 #1 (invalid manifest doesn't stop the build) | ☑ | `test_wrong_field_types_never_stop_the_build`, `test_unexpected_error_marks_only_that_repo_invalid` |
| CO-5 #2 (bad open_slots tolerated) | ☑ | `test_anything_else_is_zero_and_flagged`, `test_build_completes_with_open_slots_lots` |
| CO-5 #3 (hostile manifests) | ☑ | `tests/test_hostile_manifests.py` |
| CO-5 #4 (too many read errors → fail, keep last map) | ☑ | `test_too_many_unreadable_repos_fail_and_keep_the_last_map` |
| CO-6 #1 (manifest changes inspected) | ☑ | `extra_include` in `customs.toml`; Customs run 45175402028 on test PR #33 (closed unmerged) inspected `manifests/SAAF-Project__WhatsTheNews.yaml` and reported CLEARED |
| CO-6 #2 (nothing to inspect → NOTHING INSPECTED, passes) | ☑ | `allow-empty: true` in `.github/workflows/customs.yml`; Customs run 45175388233 on test PR #32 (code-only, closed unmerged): inspected 0 files, NOTHING INSPECTED, passed |
| CO-6 #3 (report-only, reason recorded) | ☑ | Header comment of `.github/workflows/customs.yml`; the repository has no rulesets (`gh api repos/SAAF-Project/saaf-living-map/rulesets` returns `[]`). Branch protection on `main` could not be read without an organisation admin, so its settings are not independently confirmed |
| CO-6 #4 (Customs setup change → CUS-G1) | ☐ | Partly: Customs run 44884422991 on PR #31 reported CUS-G1 for `.github/workflows/customs.yml`. That covers the workflows folder only; no run yet shows CUS-G1 for `customs.toml`, `.customs-allowlist.toml` or `.github/CODEOWNERS` (Customs v1.2.0 lists them as control files) |
| CO-6 #5 (code owner for the Customs setup) | ☑ | `.github/CODEOWNERS` lines 5–7 |
| Good output: unchanged content → unchanged file | ☑ | `test_same_inputs_keep_generated_at_and_file` |

## Evidence added in this proposal

The original CO-1–CO-6 identifiers and contributor history are preserved, including
the mandate tests and Customs evidence from PR #34. The suite now has 59 offline tests. `test_bad_nonpublic_values_are_not_quoted_in_warnings`
checks error privacy; `test_empty_input_and_negative_error_budget_keep_last_map`
checks retention on invalid build input. `test_service_manifest_is_valid_but_unconfirmed`
checks the new service manifest without inventing owner acceptance.

The existing PyYAML 6.0.3 version is retained; its official PyPI release hashes
are required by both jobs, followed by `python -m pip check`. This verifies the
selected package bytes and dependency consistency, not freedom from defects.

All these are `[code]` checks. No LLM is part of this service; upstream agent
model quality and actual mandate enforcement remain **not assessed**. Framework
references above are inherited context, not a newly verified legal crosswalk.
Record exact head, command, Python/Node versions and CI run; checkmarks in this
draft do not represent independent certification. No live/private-source build
was run for these tests and no public map artifact was regenerated.
