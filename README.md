# SAAF Living Map

**Live map:** https://saaf-project.github.io/saaf-living-map/ (rebuilt on a schedule)

*Problem.* SAAF's agents live in GitHub repos and in a portal list with a review status. Maturity, phase and dependencies are tracked by hand and go stale.

*Idea.* Each agent repo carries a small agent.yaml. A GitHub Action collects them and renders one map: islands (the SAAF portal's parts: Shared Infrastructure, Planning, Evidence Collection, Reporting, Compliance & Regulatory Assessment, AI Governance & QA, and the quarry of unassigned work), maturity (Building → Ready → Tested → Improving), dependencies and open slots. It is rebuilt on a schedule (cron at minutes 17, 37 and 57 of every hour), but GitHub may delay or skip scheduled runs, so a change in an agent repo can take hours to appear.

Maintainers can refresh the map by hand: `gh workflow run "Build living map" -R SAAF-Project/saaf-living-map`.

*Who benefits.* Participants find an agent to reuse or join. Maintainers see gaps and plan hackathon tracks. Member organisations see what SAAF has delivered and how mature it is.

*Add your agent.* Put an `agent.yaml` in your repo root (see `agent.example.yaml`), open a PR if you don't have push rights, and make sure your repo is listed in `repos.txt`, one `owner/name` per line. The next scheduled build picks it up. If the builder does not fetch a repository manifest and a seed exists in `manifests/`, the map displays the seed as its source.

*How it works.*
1. `agent.yaml` schema: see `agent.example.yaml`. `island` and `maturity` take the portal's part ids (`foundation`, `planning`, `collection`, `reporting`, `monitoring`, `governance`, `quarry`) and stage keys (`building`, `ready`, `tested`, `improving`), as agreed on [SAAF-Project/saaf-portal#7](https://github.com/SAAF-Project/saaf-portal/pull/7); the labels come from the portal, so they can change without touching any manifest. The portal's `draft-plan` and `final-plan` stages belong to a plan, not a repo, so a manifest never uses them. Two fields are proposed and not read yet: `plan` (the plan the repo implements) and `owners` (who answers for the agent and its mandate); they sit commented out in the example. Until the build reads them, a manifest that sets them still builds: the allowlist drops them and reports only their count in the build log.
2. `scripts/build_map.py` reads the manifests from the repos in `repos.txt` and writes `map.json`. `map.json` is public, so the `mandate` block is checked but not copied into it; each agent gets `has_mandate: true/false` instead (true only when the block is present and passes every check). Every other field goes through an allowlist (`PUBLISHED` in the script); anything else in a manifest is dropped; only the count is reported in the build log. `confirmed` uses a boolean supplied by the manifest. When the field is absent or has another type, the builder defaults to true for a repository manifest and false for a seed. A seed may also be used when a repository read fails. The map does not check who added the file. See the offline contributor checks below. `map.json` carries `schema_version`, currently 1, which changes only if the file's shape changes in a way readers must handle.
3. `index.html` renders `map.json` as the island map and an overview. The page accepts deep links, `#island=<id>` and `#agent=<owner/repo>`, and the address bar follows the open agent, so any view can be shared. `.nojekyll` tells GitHub Pages to serve these files as they are, without a Jekyll build.

See also: the mandate guard ([SAAF-Project/Audit-criteria PR #1](https://github.com/SAAF-Project/Audit-criteria/pull/1)) reads the same mandate block but checks different fields: output invariants and approval gates. Aligning the two sets of fields is still open.

## Prerequisites

- Python 3.12 and `pyyaml==6.0.3` (the existing version, with official release hashes in `requirements.txt`; install with `python -m pip install --require-hashes -r requirements.txt`). The offline suite is also checked locally on Python 3.9; CI establishes the pinned Python 3.12 environment.
- Node.js for deep-link and hostile-manifest rendering tests. CI explicitly installs Node 24 and verifies it is present so these tests cannot silently skip there.
- Optional `GITHUB_TOKEN` environment variable. `scripts/build_map.py` sends it when fetching `agent.yaml` from the agent repos, which private repos need. Without it, only public repos and seed manifests are read. Use `--offline` to build from the seed manifests only. In CI the token comes from the `SAAF_READ_TOKEN` secret, or else the workflow's `GITHUB_TOKEN`. Never commit a token. Keep it in your environment or in a `.env` file, which is gitignored.

## Offline contributor checks

Use a temporary destination for a seed-only map. This command leaves the
tracked `map.json` and the live data untouched.

```sh
python -m pip install --require-hashes -r requirements.txt
fixture_dir="$(mktemp -d)"
python scripts/build_map.py --offline --out "$fixture_dir/map.json"
```

To check one local manifest, run the builder's checks for required fields,
allowed values, placeholders and the mandate. Replace `agent.example.yaml` with the manifest path you want to check.

```sh
python - agent.example.yaml <<'PYTHON'
from pathlib import Path
import sys
import yaml
from scripts.build_map import check

manifest = yaml.safe_load(Path(sys.argv[1]).read_text(encoding="utf-8"))
if not isinstance(manifest, dict):
    raise SystemExit("Expected a mapping in the manifest")
warnings = check(manifest)
for warning in warnings:
    print(warning)
raise SystemExit(bool(warnings))
PYTHON
```

The single-manifest command checks those fields directly. Full map generation
also normalizes field types and checks the repository identity. Remote reads,
scheduled publication and the accuracy of reported maturity are separate.

Run the existing regression suite with `python -m unittest discover tests`.

## Limitations & human review

The README above already states these limits. They are repeated here in one place:

- Island, maturity and dependencies are **self-reported** in each repo's `agent.yaml`. The map does not check who added the file or whether the stated maturity is true.
- The card marks seed sources, and the detail panel shows the source separately from the map’s confirmation flag. Seeds default to unconfirmed. A seed used after a repository read failure carries a warning with the reason.
- The `mandate` block is checked, but only `has_mandate` is published. A `true` value means the block passes the build's checks. It does not mean the agent behaves within its mandate.
- The map has three scheduled opportunities per hour, but GitHub may delay or skip them, so the map can lag behind the repos.
- No AI model is called. The map is built by deterministic code.

Treat the map as an overview for finding and planning work, not as evidence of an agent's quality.

## Observability

- `scripts/build_map.py` prints one line per repo to the build log: `+` mapped, `-` unmapped, `x` invalid manifest, `~` count of keys dropped by the allowlist. Fetch errors go to stderr. The log is visible in the GitHub Actions run of `build-map.yml`.
- `map.json` records `generated_at`, a summary, and per-agent `source`, `source_kind`, `source_sha` and `warnings`. `source_sha` is the git blob id of the manifest text the build read (the same id `git hash-object agent.yaml` gives), so a reader can tell whether the map used the current version of the file. `read_at` is when the map began showing that version continuously. The build reuses the time from the previous map for the same repository and source hash. A version gets a new time if it returns after a different version was shown, such as a seed with different contents during a temporary read failure. When the build uses a token, it publishes these two fields for a repository manifest only if the same text can also be read without credentials. Seed files live in this public repository. Its git history shows each change, because the workflow commits it only when it changes.
- Not recorded: who changed an agent's `agent.yaml` (that history lives in the agent repo), or a separate log of failed builds beyond GitHub Actions run history, which is kept according to the SAAF organisation's retention setting (not verified here).

## License & contact

- Code: existing MIT licence, see [`LICENSE`](LICENSE) (copyright TonyBarratt100), retained unchanged.
- Maintainer: TonyBarratt100. For ordinary work, open an issue; vulnerabilities follow the private security policy below. This existing maintainer entry does not constitute acceptance of this new batch.
- Plan: none. The Living Map is shared infrastructure for all agents, not an agent with its own plan.

## Security notes

Report a weakness as the [SAAF security policy](https://github.com/SAAF-Project/.github/blob/main/SECURITY.md) describes, never in a public issue. Describe what you found, where (file and line, or URL), and how to reproduce it.

In scope: `scripts/build_map.py` and the build workflow (`.github/workflows/build-map.yml`), the published `map.json` and the map page (`index.html`, `app.js`), and the seed manifests in `manifests/`. Out of scope: the agent repositories themselves (report to their owners) and GitHub's own infrastructure.

What the map publishes, by design: `map.json` is public. It carries only the fields on the build's allowlist; an agent's mandate is checked but never published, and neither are any `owners`. The map can mark a repository manifest confirmed by default. The builder does not verify authorship or acceptance by the owners.

## Current evidence and boundaries

[AUDIT-CRITERIA.md](AUDIT-CRITERIA.md) retains the six control objectives contributed in PR #22 and PR #34 and maps them to actual tests. The service now declares its own [manifest](agent.yaml), explicitly `confirmed: false` until accepted. The offline tests use mocked GitHub reads and synthetic inputs; they also render the actual browser JavaScript under Node. No paid model or external agent execution is involved.

Invalid `confirmed`/`open_slots` values and unknown field names are never echoed into public warnings or build logs. Allowed fields such as descriptions and review metadata still become public: an allowlist is not a content-redaction service. Owners must approve their publication. An empty inventory or negative read-error budget fails before replacing the existing map.

PR tests have read-only permissions and no persisted checkout credential. Only the existing build job on main keeps write access for its map commit; manual runs on other branches cannot publish. Actions are pinned, including the existing Customs PR #31 contribution. Customs `allow-empty` means **nothing inspected**, not a successful source scan. Branch protection, token scope and source commit binding remain separate work. The schedule comes from the original PR #36. No repository settings or manual map refresh were used as test evidence.
