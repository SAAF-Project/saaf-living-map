"""source_sha and read_at: which version of a manifest the map used, and when it was first read.

Synthetic data only; no GitHub calls."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_map

T1, T2 = "2026-12-01T10:00:00+00:00", "2026-12-01T13:30:00+00:00"


def example():
    return yaml.safe_load((ROOT / "agent.example.yaml").read_text())


def clock(iso):
    """A stand-in for datetime that says it is `iso` now."""
    fixed = datetime.fromisoformat(iso)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed

    return Clock


def run_build(directory, text, now, remote=None):
    repos = Path(directory) / "repos.txt"
    repos.write_text("SAAF-Project/example\n")
    out = Path(directory) / "map.json"
    argv = ["build_map", "--repos", str(repos), "--out", str(out)]
    if remote is None:
        argv.append("--offline")
    with mock.patch.object(sys, "argv", argv), \
            mock.patch.object(build_map, "fetch_remote", return_value=remote), \
            mock.patch.object(build_map, "fetch_seed", return_value=(text, "synthetic.yaml")), \
            mock.patch.object(build_map, "datetime", clock(now)), \
            contextlib.redirect_stdout(io.StringIO()):
        build_map.main()
    return out


class BlobSha(unittest.TestCase):
    def test_it_is_the_id_git_gives_the_file(self):
        # values from `git hash-object` itself
        self.assertEqual(build_map.blob_sha("hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")
        self.assertEqual(build_map.blob_sha(""), "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")

    def test_it_agrees_with_git_on_text_that_is_not_ascii(self):
        text = "name: Ünï ✓\ndescription: café\n"
        try:
            git = subprocess.run(["git", "hash-object", "--stdin"], input=text.encode("utf-8"), capture_output=True, check=True).stdout.decode().strip()
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is not available")
        self.assertEqual(build_map.blob_sha(text), git)


class SourceSha(unittest.TestCase):
    def test_a_mapped_entry_carries_the_hash_of_the_text_it_was_built_from(self):
        text = yaml.safe_dump(example())
        e = build_map.entry("SAAF-Project/X", text, "agent.yaml", "repo")
        self.assertEqual(build_map.publish(e)[0]["source_sha"], build_map.blob_sha(text))

    def test_so_does_an_invalid_one_so_a_reader_can_tell_which_version_was_refused(self):
        for text in ("hello\n", "a: [unclosed\n"):
            e = build_map.entry("SAAF-Project/X", text, "agent.yaml", "repo")
            self.assertEqual(e["status"], "invalid")
            self.assertEqual(build_map.publish(e)[0]["source_sha"], build_map.blob_sha(text))

    def test_a_manifest_cannot_say_which_version_or_when_it_was_read(self):
        text = yaml.safe_dump(example() | {"source_sha": "0" * 40, "read_at": "1999-01-01T00:00:00+00:00"})
        e = build_map.entry("SAAF-Project/X", text, "agent.yaml", "repo")
        self.assertEqual(e["source_sha"], build_map.blob_sha(text))
        self.assertNotIn("read_at", e)

    def test_an_entry_without_a_manifest_has_neither_field(self):
        with tempfile.TemporaryDirectory() as d:
            repos = Path(d) / "repos.txt"
            repos.write_text("SAAF-Project/nothing-here\n")
            out = Path(d) / "map.json"
            with mock.patch.object(sys, "argv", ["build_map", "--offline", "--repos", str(repos), "--out", str(out)]), \
                    mock.patch.object(build_map, "fetch_seed", return_value=(None, None)), \
                    contextlib.redirect_stdout(io.StringIO()):
                build_map.main()
            entry = json.loads(out.read_text())["agents"][0]
            self.assertEqual(entry["status"], "unmapped")
            self.assertNotIn("source_sha", entry)
            self.assertNotIn("read_at", entry)


class StampReads(unittest.TestCase):
    def agents(self, **sha_by_repo):
        return {r: {"repo": r, "source_sha": s} for r, s in sha_by_repo.items()}

    def test_a_version_seen_before_keeps_its_time_and_a_new_one_gets_now(self):
        old = {"agents": [{"repo": "a/x", "source_sha": "aaa", "read_at": T1}, {"repo": "a/y", "source_sha": "bbb", "read_at": T1}]}
        agents = self.agents(**{"a/x": "aaa", "a/y": "changed", "a/z": "new"})
        build_map.stamp_reads(agents, old, T2)
        self.assertEqual([agents[r]["read_at"] for r in ("a/x", "a/y", "a/z")], [T1, T2, T2])

    def test_a_version_that_comes_back_after_a_change_counts_as_new(self):
        agents = self.agents(**{"a/x": "aaa"})
        build_map.stamp_reads(agents, {"agents": [{"repo": "a/x", "source_sha": "other", "read_at": T1}]}, T2)
        self.assertEqual(agents["a/x"]["read_at"], T2)

    def test_entries_without_a_hash_are_left_alone(self):
        agents = {"a/ghost": {"repo": "a/ghost", "status": "unmapped"}}
        build_map.stamp_reads(agents, {"agents": []}, T2)
        self.assertNotIn("read_at", agents["a/ghost"])

    def test_a_missing_or_damaged_old_map_is_not_a_problem(self):
        for old in (None, [], "text", {"agents": "nope"}, {"agents": [None, 3, {"repo": "a/x"}, {"repo": "a/x", "source_sha": "aaa", "read_at": 5}]}):
            agents = self.agents(**{"a/x": "aaa"})
            build_map.stamp_reads(agents, old, T2)
            self.assertEqual(agents["a/x"]["read_at"], T2)


class WholeBuild(unittest.TestCase):
    def test_the_map_carries_both_fields(self):
        with tempfile.TemporaryDirectory() as d:
            text = yaml.safe_dump(example())
            entry = json.loads(run_build(d, text, T1).read_text())["agents"][0]
            self.assertEqual((entry["source_sha"], entry["read_at"]), (build_map.blob_sha(text), T1))

    def test_an_unchanged_manifest_gives_an_unchanged_file_so_the_workflow_makes_no_commit(self):
        with tempfile.TemporaryDirectory() as d:
            text = yaml.safe_dump(example())
            first = run_build(d, text, T1).read_text()
            second = run_build(d, text, T2).read_text()  # three hours later, same manifest
            self.assertEqual(first, second)
            self.assertIn(T1, second)
            self.assertNotIn(T2, second)

    def test_a_changed_manifest_gets_a_new_hash_and_a_new_time(self):
        with tempfile.TemporaryDirectory() as d:
            run_build(d, yaml.safe_dump(example()), T1)
            changed = yaml.safe_dump(example() | {"description": "Changed on purpose."})
            entry = json.loads(run_build(d, changed, T2).read_text())["agents"][0]
            self.assertEqual((entry["source_sha"], entry["read_at"]), (build_map.blob_sha(changed), T2))

    def test_public_manifest_check_sends_no_credentials(self):
        source = "https://raw.githubusercontent.com/SAAF-Project/example/main/agent.yaml"
        text = "synthetic manifest"
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "fixture"}), \
                mock.patch.object(build_map.urllib.request, "urlopen", return_value=io.BytesIO(text.encode())) as urlopen:
            self.assertTrue(build_map.public_manifest_matches(source, text))
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, source)
        self.assertFalse(request.has_header("Authorization"))
        with mock.patch.object(build_map.urllib.request, "urlopen", return_value=io.BytesIO(b"different manifest")):
            self.assertFalse(build_map.public_manifest_matches(source, text))
        with mock.patch.object(build_map.urllib.request, "urlopen", side_effect=OSError("synthetic read failure")):
            self.assertFalse(build_map.public_manifest_matches(source, text))

    def test_private_repository_reads_omit_provenance(self):
        valid = example() | {"repo": "SAAF-Project/example"}
        valid.pop("confirmed", None)
        implicit = yaml.safe_dump(valid)
        explicit = yaml.safe_dump(valid | {"confirmed": True})
        seed = yaml.safe_dump(valid | {"description": "Public seed."})
        for manifest in (implicit, explicit, "[broken"):
            with self.subTest(manifest=manifest), tempfile.TemporaryDirectory() as d, \
                    mock.patch.dict(os.environ, {"GITHUB_TOKEN": "fixture"}), \
                    mock.patch.object(build_map, "public_manifest_matches", return_value=False):
                remote = (manifest, "synthetic credentialed source", None)
                private_map = json.loads(run_build(d, seed, T1, remote).read_text())
                private = private_map["agents"][0]
                self.assertEqual(private["source"], remote[1])
                self.assertEqual(private["confirmed"], manifest != "[broken")
                self.assertEqual(private_map["summary"]["confirmed"], int(manifest != "[broken"))
                self.assertNotIn("source_sha", private)
                self.assertNotIn("read_at", private)
                self.assertNotIn("confirmation_basis", private)
                public_seed = json.loads(run_build(d, seed, T2).read_text())["agents"][0]
                self.assertEqual(public_seed["source_sha"], build_map.blob_sha(seed))
                self.assertEqual(public_seed["read_at"], T2)
                self.assertEqual(public_seed["confirmation_basis"], "seed_default")

    def test_recovery_after_a_different_seed_restarts_read_at(self):
        manifest = example() | {"repo": "SAAF-Project/example"}
        active = yaml.safe_dump(manifest)
        seed = yaml.safe_dump(manifest | {"description": "Synthetic fallback."})
        recovered_at = "2026-12-01T14:00:00+00:00"
        remote = (active, "synthetic repository manifest", None)
        with tempfile.TemporaryDirectory() as d:
            first = json.loads(run_build(d, seed, T1, remote).read_text())["agents"][0]
            failed = (None, None, "synthetic read failure")
            fallback = json.loads(run_build(d, seed, T2, failed).read_text())["agents"][0]
            recovered = json.loads(run_build(d, seed, recovered_at, remote).read_text())["agents"][0]
        self.assertEqual((first["source_kind"], first["read_at"]), ("repo", T1))
        self.assertEqual((fallback["source_kind"], fallback["read_at"]), ("seed", T2))
        self.assertNotEqual(first["source_sha"], fallback["source_sha"])
        self.assertTrue(any("synthetic read failure" in message for message in fallback["warnings"]))
        self.assertEqual((recovered["source_kind"], recovered["read_at"]), ("repo", recovered_at))
        self.assertEqual(first["source_sha"], recovered["source_sha"])
        self.assertEqual(first["warnings"], recovered["warnings"])

    def test_the_first_build_after_this_change_stamps_every_agent_once(self):
        with tempfile.TemporaryDirectory() as d:
            text = yaml.safe_dump(example())
            out = run_build(d, text, T1)
            old = json.loads(out.read_text())
            for a in old["agents"]:
                a.pop("read_at", None); a.pop("source_sha", None)
            out.write_text(json.dumps(old, indent=2) + "\n")  # a map from before the change
            entry = json.loads(run_build(d, text, T2).read_text())["agents"][0]
            self.assertEqual(entry["read_at"], T2)
            self.assertEqual(json.loads(run_build(d, text, "2026-12-02T00:00:00+00:00").read_text())["agents"][0]["read_at"], T2)


if __name__ == "__main__":
    unittest.main()
