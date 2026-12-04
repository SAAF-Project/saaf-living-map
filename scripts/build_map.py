#!/usr/bin/env python3
"""Collect agent.yaml manifests from SAAF agent repos and write map.json.

For each repo listed in repos.txt the script tries, in order:
  1. agent.yaml in the repo itself (main, then master branch)
  2. a seed manifest in manifests/<owner>__<repo>.yaml in this repo
Repos with neither still appear on the map as "unmapped".

Usage:  python scripts/build_map.py [--repos repos.txt] [--out map.json] [--offline]
"""
import argparse, hashlib, json, os, re, sys, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
# Island ids and maturity stage keys are the SAAF portal's own (agreed on
# SAAF-Project/saaf-portal#7): manifests carry the id or key, labels may change on
# the portal side without touching any manifest. Order follows the portal.
ISLANDS = {
    "foundation": "Shared Infrastructure",
    "planning": "GIAS Audit Planning Pipeline",
    "collection": "Evidence Collection & Extraction",
    "reporting": "Reporting & Visualization",
    "monitoring": "Compliance & Regulatory Assessment",
    "governance": "AI Governance & Quality Assurance",
    "quarry": "Not yet assigned to a track",
}
# The portal's draft-plan and final-plan stages belong to a plan, not a repo,
# so a manifest never carries them.
MATURITY = {"building": "Building", "ready": "Ready", "tested": "Tested",
            "improving": "Improving"}
PLAN_STAGES = ["draft-plan", "final-plan"]
READY_ONWARD = ["ready", "tested", "improving"]
REQUIRED = ["name", "repo", "island", "maturity", "description"]
# The only fields an agent entry in map.json may carry. map.json is public and
# manifests may come from private repos, so anything else a manifest declares is
# dropped (only their count is logged) rather than passed through.
PUBLISHED = ["name", "repo", "island", "maturity", "category", "language", "description",
             "tags", "depends_on", "used_by", "open_slots", "status", "source_kind", "source",
             "source_sha", "read_at", "warnings", "has_mandate", "confirmed", "confirmation_basis", "review"]
# Published fields that must be text, and lists whose items must be text. Anything
# else is coerced or dropped with a warning, so one manifest cannot crash the build.
TEXT_FIELDS = ["name", "island", "maturity", "category", "language", "description"]
TEXT_LISTS = ["tags", "depends_on"]
# A template blank such as "[Agent name]" or "[repo-name]" that was never filled in.
# Two or more words, or a hyphenated name, inside brackets: "[UC7]" or "[beta]" is ordinary text.
PLACEHOLDER = re.compile(r"\[(?=[^\[\]]*[A-Za-z])[^\[\]]*[ -][^\[\]]*\]")
# Actions every mandate should forbid (the "agents gone rogue" baseline).
BASELINE_FORBIDDEN = ["change_own_config"]


def fetch_remote(repo):
    """Return (text, url, error). error is None when the file was read, or when the
    repo simply has no agent.yaml (404 on both branches); otherwise it says why the
    repo could not be read, so the fallback to a seed is never silent."""
    token = os.environ.get("GITHUB_TOKEN")
    error = None
    for branch in ("main", "master"):
        url = f"https://raw.githubusercontent.com/{repo}/{branch}/agent.yaml"
        req = urllib.request.Request(url)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read().decode("utf-8"), url, None
        except urllib.error.HTTPError as e:
            if e.code != 404:
                error = f"HTTP {e.code}"
                print(f"  ! {repo}@{branch}: {error}", file=sys.stderr)
        except Exception as e:  # network trouble: fall back to seed, but say so
            error = "network error"
            print(f"  ! {repo}@{branch}: {type(e).__name__}", file=sys.stderr)
            break
    return None, None, error


def public_manifest_matches(source, text):
    """Check that the exact manifest can also be fetched without credentials."""
    try:
        request = urllib.request.Request(source)
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.read().decode("utf-8") == text
    except (OSError, ValueError):
        return False


def fetch_seed(repo):
    p = ROOT / "manifests" / (repo.replace("/", "__") + ".yaml")
    # bytes, decoded as they are: no newline translation, so source_sha matches the file in git
    return (p.read_bytes().decode("utf-8"), str(p.relative_to(ROOT))) if p.exists() else (None, None)


def blob_sha(text):
    """The id git gives a file with this content (`git hash-object`): the SHA-1 of "blob <size>",
    a NUL byte and the bytes. It is worked out from the text the build read, so it can be compared
    with the id of the same file in the repository without another request. It says which version
    of the manifest the map used; it reveals nothing of the content."""
    data = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def coerce_types(m):
    """Make every published field the type the build and the page expect. A number,
    date or true/false where text belongs becomes text; a list or mapping is dropped.
    List items that are not text are dropped. Returns warnings (they name the field,
    never its value)."""
    w = []
    for f in TEXT_FIELDS:
        v = m.get(f)
        if v is None or isinstance(v, str):
            continue
        if isinstance(v, (list, dict)):
            del m[f]
            w.append(f"{f} must be text; ignored")
        else:
            m[f] = str(v)
            w.append(f"{f} must be text")
    for f in TEXT_LISTS:
        items = as_list(m.get(f))
        kept = [x for x in items if isinstance(x, str) and x.strip()]
        m[f] = kept
        if len(kept) < len(items):
            n = len(items) - len(kept)
            w.append(f"{n} {f} entr{'ies' if n > 1 else 'y'} not text; ignored")
    return w


def normalize_forbidden(mandate):
    """Accept plain names or {action, rationale} entries; return list of dicts."""
    out = []
    for f in as_list(mandate.get("forbidden_actions")):
        if isinstance(f, dict):
            out.append({"action": str(f.get("action", "")), "rationale": f.get("rationale")})
        else:
            out.append({"action": str(f), "rationale": None})
    mandate["forbidden_actions"] = out
    return out


def check(m):
    """Return a list of human-readable warnings for one manifest."""
    w = [f"missing field: {f}" for f in REQUIRED if not m.get(f)]
    if m.get("island") and m["island"] not in ISLANDS:
        w.append(f"unknown island: {m['island']} (use one of: {', '.join(ISLANDS)})")
    if m.get("maturity") in PLAN_STAGES:
        w.append(f"maturity {m['maturity']} is a plan stage; a repo starts at building")
    elif m.get("maturity") and m["maturity"] not in MATURITY:
        w.append(f"unknown maturity: {m['maturity']} (use one of: {', '.join(MATURITY)})")
    return w + check_placeholders(m) + check_mandate(m)


def check_placeholders(m):
    """Warn about template blanks left in the published text fields or the mandate's
    purpose. Warnings name the field, never its text."""
    w = [f"{f} still has a template placeholder" for f in TEXT_FIELDS
         if isinstance(m.get(f), str) and PLACEHOLDER.search(m[f])]
    for f in TEXT_LISTS:
        n = sum(1 for x in as_list(m.get(f)) if isinstance(x, str) and PLACEHOLDER.search(x))
        if n:
            w.append(f"{n} {f} entr{'ies' if n > 1 else 'y'} still a template placeholder")
    mandate = m.get("mandate")
    if isinstance(mandate, dict) and isinstance(mandate.get("purpose"), str) and PLACEHOLDER.search(mandate["purpose"]):
        w.append("mandate purpose still has a template placeholder")
    return w


def check_mandate(m):
    """Return warnings about the mandate block alone."""
    w = []
    mandate = m.get("mandate")
    if not isinstance(mandate, dict):
        w.append("no mandate block")
        return w
    tools = as_list(mandate.get("allowed_tools"))
    allowed = {t for t in tools if isinstance(t, str)}
    if len(allowed) < len(tools):
        w.append("allowed_tools must be a list of names")
    fl = normalize_forbidden(mandate)
    forbidden = {f["action"] for f in fl}
    # Warnings count rather than name mandate items: they are published in map.json.
    clash = allowed & forbidden
    if clash:
        w.append(f"{len(clash)} tool{'s' if len(clash) > 1 else ''} both allowed and forbidden")
    for f in BASELINE_FORBIDDEN:
        if f not in forbidden:
            w.append(f"mandate does not forbid {f}")
    if not mandate.get("trusted_inputs"):
        w.append("mandate lists no trusted inputs")
    missing = [f["action"] for f in fl if not f["rationale"]]
    if missing:
        w.append(f"{len(missing)} forbidden action{'s' if len(missing) > 1 else ''} without rationale")
    if not mandate.get("evidence_policy"):
        w.append("mandate has no evidence policy")
    if not mandate.get("human_approval_required_for"):
        w.append("mandate has no human approval step")
    if m.get("maturity") in READY_ONWARD and not mandate.get("max_runtime_minutes"):
        w.append(f"{m['maturity']} agent without max_runtime_minutes")
    return w


def confirmed(m, kind):
    """Keep the supplied boolean or use the established default for its source."""
    v = m.get("confirmed")
    if isinstance(v, bool):
        return v, None
    default = kind == "repo"
    if v is None:
        return default, None
    return default, "confirmed must be true or false; source default used"


def open_slots(m):
    """The manifest's open_slots if it is a whole number (or absent), else 0 with a
    warning, so one bad manifest cannot stop the build."""
    v = m.get("open_slots")
    if v is None or (isinstance(v, int) and not isinstance(v, bool)):
        return v, None
    return 0, "open_slots must be a whole number; using 0"


def entry(repo, text, src, kind):
    """Build the map entry for one manifest text (not yet filtered: see publish)."""
    sha = blob_sha(text)
    try:
        m = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        # Never publish the parser's message: it can quote the manifest, and a
        # private repo's manifest must not leak into the public map or build log.
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        return {"repo": repo, "name": repo.split("/")[-1], "status": "invalid",
                "source": src, "source_sha": sha, "has_mandate": False, "confirmed": False,
                "warnings": [f"manifest is not valid YAML{where}"]}
    if not isinstance(m, dict):
        return {"repo": repo, "name": repo.split("/")[-1], "status": "invalid",
                "source": src, "source_sha": sha, "has_mandate": False, "confirmed": False,
                "warnings": ["manifest is not a mapping"]}
    # The repo is the one we fetched from (repos.txt), never what the manifest claims,
    # so one manifest cannot pose as another agent.
    claimed = m.get("repo")
    m["repo"] = repo
    m.pop("used_by", None)      # computed from depends_on, never taken from a manifest
    m.pop("read_at", None)      # set by the build (stamp_reads), never taken from a manifest
    typed = coerce_types(m)
    m["status"] = "mapped"
    m["source_kind"] = kind
    m["source"] = src
    m["source_sha"] = sha
    m["warnings"] = typed + check(m)
    if claimed and claimed != repo:
        m["warnings"].append("manifest names a different repo; the repo it was read from is used")
    if isinstance(m.get("confirmed"), bool):
        m["confirmation_basis"] = "manifest"
    else:
        m["confirmation_basis"] = "repository_default" if kind == "repo" else "seed_default"
    m["confirmed"], bad = confirmed(m, kind)
    if bad:
        m["warnings"].append(bad)
    if "open_slots" in m:
        m["open_slots"], bad = open_slots(m)
        if bad:
            m["warnings"].append(bad)
    # Publish only whether a clean mandate exists, never the block itself.
    m["has_mandate"] = isinstance(m.get("mandate"), dict) and not check_mandate(m)
    m.pop("mandate", None)
    return m


def publish(m):
    """Keep only the allowlisted fields. Returns (entry, dropped key names)."""
    dropped = sorted((k for k in m if k not in PUBLISHED), key=str)
    return {k: m[k] for k in PUBLISHED if k in m}, dropped


def render(out):
    # default=str: a date or other YAML type in a free-form field (e.g. review)
    # becomes text instead of stopping the build.
    return json.dumps(out, indent=2, ensure_ascii=False, default=str) + "\n"


def load_previous(path):
    """The map written by the last build, or None when there is none or it cannot be read."""
    try:
        old = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return old if isinstance(old, dict) else None


def stamp_reads(agents, old_map, now):
    """Set read_at on every entry that has a source_sha: the time of the first build that read this
    version of the manifest. A version the last map already had keeps its time. So an unchanged
    manifest gives an unchanged map (see keep_generated_at), and the workflow makes no commit."""
    old_agents = old_map.get("agents") if isinstance(old_map, dict) else None
    seen = {}
    for a in old_agents if isinstance(old_agents, list) else []:
        if isinstance(a, dict) and isinstance(a.get("source_sha"), str) and isinstance(a.get("read_at"), str):
            seen[(a.get("repo"), a["source_sha"])] = a["read_at"]
    for m in agents.values():
        if m.get("source_sha"):
            m["read_at"] = seen.get((m["repo"], m["source_sha"]), now)


def keep_generated_at(out, path):
    """If the map at path is identical to out apart from generated_at, reuse its
    generated_at, so the file comes out byte-for-byte unchanged and the workflow
    makes no commit. generated_at then means when the content last changed."""
    try:
        old_text = Path(path).read_text("utf-8")
        old = json.loads(old_text)
    except (OSError, ValueError):
        return out
    if not isinstance(old, dict) or not isinstance(old.get("generated_at"), str):
        return out
    candidate = out | {"generated_at": old["generated_at"]}
    return candidate if render(candidate) == old_text else out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repos", default=str(ROOT / "repos.txt"))
    ap.add_argument("--out", default=str(ROOT / "map.json"))
    ap.add_argument("--offline", action="store_true", help="only use seed manifests")
    ap.add_argument("--max-read-errors", type=int, default=2,
                    help="fail without writing the map when more repos than this cannot be read")
    a = ap.parse_args()

    repos = [l.split("#")[0].strip() for l in Path(a.repos).read_text().splitlines()]
    repos = [r for r in repos if r]
    if not repos:
        ap.error("repository list is empty; map.json not written")
    if a.max_read_errors < 0:
        ap.error("--max-read-errors must be non-negative; map.json not written")

    agents = {}
    read_errors = []
    for repo in repos:
        text, src, err = (None, None, None) if a.offline else fetch_remote(repo)
        kind = "repo"
        if err:
            read_errors.append(repo)
        if text is None:
            text, src = fetch_seed(repo)
            kind = "seed"
        unread = [f"could not read agent.yaml from the repo ({err}); showing the seed instead"] if err else []
        if text is None:
            agents[repo] = {"repo": repo, "name": repo.split("/")[-1], "status": "unmapped",
                            "has_mandate": False, "confirmed": False,
                            "warnings": unread + ["no agent.yaml in repo and no seed manifest"]}
            print(f"  - {repo}: unmapped")
            continue
        try:
            m = entry(repo, text, src, kind)
        except Exception as e:  # a last line of defence: one manifest never stops the map
            print(f"  ! {repo}: {type(e).__name__} while processing the manifest", file=sys.stderr)
            m = {"repo": repo, "name": repo.split("/")[-1], "status": "invalid",
                 "source": src, "source_sha": blob_sha(text), "has_mandate": False, "confirmed": False,
                 "warnings": ["manifest could not be processed"]}
        m["warnings"] = unread + m["warnings"]
        if kind == "repo" and os.environ.get("GITHUB_TOKEN") and not public_manifest_matches(src, text):
            m.pop("source_sha", None)
            m.pop("read_at", None)
            m.pop("confirmation_basis", None)
        if m["status"] == "invalid":
            agents[repo] = m
            print(f"  x {repo}: invalid manifest")
            continue
        m, dropped = publish(m)
        agents[repo] = m
        print(f"  + {repo}: {kind} ({len(m['warnings'])} warnings)")
        if dropped:
            print(f"  ~ {repo}: dropped {len(dropped)} keys not in the allowlist")

    # Too many unreadable repos means the token or GitHub is broken, not the manifests:
    # keep the last good map and fail the job, instead of quietly publishing seeds.
    if len(read_errors) > a.max_read_errors:
        print(f"could not read {len(read_errors)} repos (limit {a.max_read_errors}): "
              f"{', '.join(read_errors)}; map.json not written", file=sys.stderr)
        sys.exit(1)

    # Dependencies pointing at repos we don't track become ghost nodes.
    for m in list(agents.values()):
        for d in m.get("depends_on", []):
            if d not in agents:
                agents[d] = {"repo": d, "name": d.split("/")[-1], "status": "unmapped",
                             "has_mandate": False, "confirmed": False,
                             "warnings": ["referenced as a dependency but not in repos.txt"]}

    # Reverse edges: who uses me.
    for m in agents.values():
        m["used_by"] = []
    for m in agents.values():
        for d in m.get("depends_on", []):
            agents[d]["used_by"].append(m["repo"])

    # When each version of a manifest was first read; unchanged versions keep their time.
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stamp_reads(agents, load_previous(a.out), now)

    # Every entry, whatever its status, goes through the same allowlist.
    agents = {r: publish(m)[0] for r, m in agents.items()}
    mapped = [m for m in agents.values() if m["status"] == "mapped"]
    out = {
        "schema_version": 1,
        "generated_at": now,
        "islands": [{"id": k, "label": v} for k, v in ISLANDS.items()],
        "maturity_levels": [{"key": k, "label": v} for k, v in MATURITY.items()],
        "summary": {
            "agents": len(agents),
            "mapped": len(mapped),
            "unmapped": len(agents) - len(mapped),
            "open_slots": sum(int(m.get("open_slots") or 0) for m in mapped),
            "by_maturity": {k: sum(1 for m in mapped if m.get("maturity") == k) for k in MATURITY},
            "by_island": {k: sum(1 for m in mapped if m.get("island") == k) for k in ISLANDS},
            "with_warnings": sum(1 for m in mapped if m["warnings"]),
            "confirmed": sum(1 for m in mapped if m["confirmed"]),
        },
        "agents": sorted(agents.values(), key=lambda m: (m["status"] != "mapped", m["repo"].lower())),
    }
    out = keep_generated_at(out, a.out)
    Path(a.out).write_text(render(out), "utf-8")
    print(f"wrote {a.out}: {out['summary']}")


if __name__ == "__main__":
    main()
