"""The page must describe an unconfirmed agent by where its manifest came from.

An agent can be unconfirmed for two reasons: the map is showing a seed manifest
because the repo has no agent.yaml, or the repo's own agent.yaml sets
confirmed: false. Only the first may be described as having no agent.yaml of its
own. Renders map.json with the page's own app.js (tests/render_page.js, under node).
Run: python -m unittest discover tests
"""
import json, re, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NO_FILE = "no agent.yaml of its own"


def agent(repo, kind, confirmed):
    return {"repo": repo, "name": repo.split("/")[1], "status": "mapped", "island": "planning",
            "maturity": "building", "source_kind": kind, "confirmed": confirmed,
            "has_mandate": False, "warnings": [], "depends_on": [], "used_by": [], "tags": []}


@unittest.skipUnless(shutil.which("node"), "node is not installed; tests/render_page.js needs it")
class ConfirmedWording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((ROOT / "map.json").read_text("utf-8"))
        data["agents"] = [agent("SAAF-Project/seed-only", "seed", False),
                          agent("SAAF-Project/own-file-unconfirmed", "repo", False),
                          agent("SAAF-Project/own-file-confirmed", "repo", True)]
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "map.json"
            out.write_text(json.dumps(data), "utf-8")
            r = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "render_page.js"), str(out)],
                               cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            raise AssertionError("tests/render_page.js failed:\n" + r.stdout + r.stderr)
        cls.html = json.loads(r.stdout)

    def card(self, repo):
        """The card button for this repo, from the main board."""
        cards = re.findall(r'<button class="card[^"]*" data-repo="([^"]+)"[^>]*>(.*?)</button>',
                           "".join(self.html), re.S)
        found = [body for r, body in cards if r == repo]
        self.assertTrue(found, f"no card rendered for {repo}")
        return found[0]

    def panel(self, repo):
        """The Confirmed line of this repo's detail panel."""
        lines = [re.search(r"<dt>Confirmed</dt><dd>(.*?)</dd>", h, re.S).group(1)
                 for h in self.html if "<dt>Confirmed</dt>" in h and f"github.com/{repo}" in h]
        self.assertTrue(lines, f"no detail panel rendered for {repo}")
        return lines[0]

    def test_seed_says_the_repo_has_no_agent_yaml(self):
        self.assertIn(NO_FILE, self.card("SAAF-Project/seed-only"))
        self.assertIn(NO_FILE, self.panel("SAAF-Project/seed-only"))

    def test_own_agent_yaml_is_never_described_as_missing(self):
        repo = "SAAF-Project/own-file-unconfirmed"
        self.assertIn("unconfirmed", self.card(repo))
        self.assertNotIn(NO_FILE, self.card(repo))
        self.assertNotIn(NO_FILE, self.panel(repo))
        self.assertIn("sets confirmed: false", self.panel(repo))

    def test_confirmed_is_not_presented_as_verified(self):
        repo = "SAAF-Project/own-file-confirmed"
        self.assertNotIn("unconfirmed", self.card(repo))
        self.assertIn("not independently verified", self.panel(repo))

    def test_counter_counts_confirmed_not_files(self):
        self.assertFalse(any("with their own agent.yaml" in h for h in self.html))


if __name__ == "__main__":
    unittest.main()
