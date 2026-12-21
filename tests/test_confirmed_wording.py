"""Render source and confirmation from the normal publisher's JSON without network I/O."""
import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import build_map


@unittest.skipUnless(shutil.which('node'), 'node is not installed; tests/render_page.js needs it')
class ConfirmedWording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cases = [
            ('repo-confirmed', 'repo', True, None),
            ('repo-unconfirmed', 'repo', False, None),
            ('repo-default', 'repo', None, None),
            ('seed-default', 'seed', None, None),
            ('seed-confirmed', 'seed', True, None),
            ('fallback-default', 'seed', None, 'HTTP 503'),
            ('fallback-confirmed', 'seed', True, 'HTTP 503'),
        ]
        remote, seeds = {}, {}
        for name, kind, confirmed, error in cases:
            repo = f'Synthetic/{name}'
            manifest = dict(name=name, repo=repo, island='planning', maturity='building',
                            description='Synthetic local render fixture.')
            if confirmed is not None:
                manifest['confirmed'] = confirmed
            text = yaml.safe_dump(manifest)
            if kind == 'repo':
                remote[repo] = (text, 'agent.yaml', None)
            else:
                remote[repo] = (None, None, error)
                seeds[repo] = (text, f'manifests/{name}.yaml')

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'map.json'
            repos = Path(directory) / 'repos.txt'
            repos.write_text('\n'.join(remote) + '\n', encoding='utf-8')
            argv = ['build_map.py', '--repos', str(repos), '--out', str(out)]
            with mock.patch.object(build_map, 'fetch_remote', side_effect=remote.__getitem__), \
                    mock.patch.object(build_map, 'fetch_seed', side_effect=seeds.__getitem__), \
                    mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
                build_map.main()
            data = json.loads(out.read_text(encoding='utf-8'))
            cls.entries = {a['name']: a for a in data['agents']}
            cls.confirmed_total = data['summary']['confirmed']
            # Older snapshots may omit these fields. This extra row exercises the UI only.
            legacy = cls.entries['repo-default'].copy()
            legacy.update(name='legacy', repo='Synthetic/legacy')
            del legacy['source_kind'], legacy['confirmed']
            legacy.pop('confirmation_basis', None)
            data['agents'].append(legacy)
            for name in ('legacy-no-basis', 'legacy-unbound', 'unknown-basis'):
                row = cls.entries['repo-default'].copy()
                row.update(name=name, repo=f'Synthetic/{name}')
                if name == 'legacy-no-basis':
                    row.pop('confirmation_basis', None)
                elif name == 'legacy-unbound':
                    row.pop('source_sha')
                else:
                    row['confirmation_basis'] = 'unrecognized'
                data['agents'].append(row)
            out.write_text(json.dumps(data), encoding='utf-8')
            result = subprocess.run([shutil.which('node'), str(ROOT / 'tests' / 'render_page.js'), str(out)],
                                    cwd=ROOT, capture_output=True, text=True, check=True)
        cls.html = json.loads(result.stdout)

    def card(self, name):
        pattern = rf'<button class="card[^"]*" data-repo="Synthetic/{name}"[^>]*>(.*?)</button>'
        for html in self.html:
            match = re.search(pattern, html, re.S)
            if match:
                return match.group(1)
        self.fail(f'no card rendered for {name}')

    def panel(self, name):
        for html in self.html:
            if f'href="https://github.com/Synthetic/{name}"' in html:
                return html
        self.fail(f'no detail panel rendered for {name}')

    def field(self, name, label):
        match = re.search(rf'<dt>{label}</dt><dd>(.*?)</dd>', self.panel(name), re.S)
        self.assertIsNotNone(match, f'no {label} field rendered for {name}')
        return match.group(1)

    def assert_confirmation(self, name, confirmed):
        self.assertIs(self.entries[name]['confirmed'], confirmed)
        self.assertEqual('>unconfirmed</span>' in self.card(name), not confirmed)
        expected = ('yes, marked confirmed in the map (not independently verified)' if confirmed
                    else 'no, marked unconfirmed in the map')
        self.assertEqual(self.field(name, 'Confirmed'), expected)

    def test_repo_source_and_confirmation_are_separate(self):
        for name, confirmed in [('repo-confirmed', True), ('repo-unconfirmed', False), ('repo-default', True)]:
            with self.subTest(name=name):
                self.assertNotIn('>seed manifest</span>', self.card(name))
                self.assertEqual(self.field(name, 'Source'), 'agent.yaml in the agent repository')
                self.assert_confirmation(name, confirmed)

    def test_seed_source_visible_with_either_confirmation(self):
        for prefix in ('seed', 'fallback'):
            for state, confirmed in [('default', False), ('confirmed', True)]:
                name = f'{prefix}-{state}'
                with self.subTest(name=name):
                    self.assertIn('>seed manifest</span>', self.card(name))
                    self.assertEqual(self.field(name, 'Source'), 'seed manifest in the Living Map repository')
                    self.assert_confirmation(name, confirmed)

    def test_read_failure_warning_stays_visible_alongside_both_seed_states(self):
        warning = 'could not read agent.yaml from the repo (HTTP 503); showing the seed instead'
        for state in ('default', 'confirmed'):
            with self.subTest(state=state):
                name = f'fallback-{state}'
                self.assertIn(warning, self.card(name))
                self.assertIn(f'<li>{warning}</li>', self.panel(name))
                self.assertNotIn(warning, self.panel(f'seed-{state}'))

    def test_legacy_snapshot_does_not_imply_a_source_or_confirmation(self):
        self.assertEqual(self.field('legacy', 'Source'), 'source not recorded in the map')
        self.assertEqual(self.field('legacy', 'Confirmed'), 'unknown: status not recorded in the map')
        self.assertNotIn('>seed manifest</span>', self.card('legacy'))
        self.assertNotIn('>unconfirmed</span>', self.card('legacy'))

    def test_explanation_distinguishes_explicit_defaults_and_legacy_evidence(self):
        expected = {
            'repo-confirmed': 'Explicit manifest value',
            'repo-default': 'Repository-source default',
            'seed-default': 'Seed-source default',
            'seed-confirmed': 'Explicit manifest value',
            'fallback-default': 'Seed-source default',
            'legacy-no-basis': 'Basis unavailable',
            'legacy-unbound': 'Manifest revision unavailable',
            'unknown-basis': 'Basis unavailable',
        }
        for name, label in expected.items():
            with self.subTest(name=name):
                self.assertEqual(self.field(name, 'Confirmation basis'), label)
        self.assertEqual(self.confirmed_total, 4)

    def test_counter_counts_confirmed_not_files(self):
        self.assertEqual(self.confirmed_total, 4)
        self.assertTrue(any('<b>4</b><span>confirmed</span>' in html for html in self.html))
        self.assertFalse(any('with their own agent.yaml' in html for html in self.html))


if __name__ == '__main__':
    unittest.main()
