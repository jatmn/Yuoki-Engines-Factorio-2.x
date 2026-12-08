#!/usr/bin/env python3
"""Exercise release preparation through its CLI and the real ZIP tools."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import shutil
import subprocess
import sys
import textwrap
import unittest
from unittest.mock import patch
import zipfile

from release_metadata import LAYOUT, SEPARATOR, finalize, package_metadata, require_stable_dates
from test_package import PackageSourceTests


class ReleaseTests(unittest.TestCase):
    git = PackageSourceTests.git

    def setUp(self):
        PackageSourceTests.setUp(self)
        shutil.copy(Path(__file__).with_name('prepare_release.py'), self.root / 'tools')
        info = json.loads((self.root / 'info.json').read_text())
        info.update(version='1.3.1', factorio_version='2.1', dependencies=['base >= 2.1.20', 'Yuoki >= 1.3.0'])
        # Stable notes in these fixtures use Factorio's legacy date text, which
        # is packaged only when info.json has no date key.
        info.pop('date', None)
        (self.root / 'info.json').write_text(json.dumps(info))
        (self.root / '.github').mkdir()
        (self.root / '.github/.release-please-manifest.json').write_text('{".": "1.3.1"}\n')
        (self.root / '.github/version.txt').write_text('1.3.1\n')
        self.notes = 'Version: 1.3.1\nDate: 30. 10. 2026\n  Fixes:\n    - Restored graphics.\n'
        self.changelog = '-' * 99 + '\n' + self.notes + '-' * 99 + '\nVersion: 1.3.0\n  Changes:\n    - Old history.\n'
        (self.root / 'changelog.txt').write_text(self.changelog)
        self.git('add', '.')

    def prepare(self, tag='v1.3.1'):
        return subprocess.run([
            sys.executable, str(self.root / 'tools/prepare_release.py'),
            '--tag', tag, '--output', str(self.output),
        ], cwd=self.root, capture_output=True, text=True)

    def test_installable_zip_preserves_changelog(self):
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(self.output / 'yi_engines_1.3.1.zip') as archive:
            self.assertEqual(json.loads(archive.read('yi_engines_1.3.1/info.json'))['version'], '1.3.1')
            self.assertEqual(archive.read('yi_engines_1.3.1/changelog.txt').decode(), self.changelog)
            self.assertFalse(any('/.github/' in name or '/tools/' in name for name in archive.namelist()))
        before = (self.output / 'yi_engines_1.3.1.zip').read_bytes()
        self.assertEqual(self.prepare().returncode, 0)
        self.assertEqual((self.output / 'yi_engines_1.3.1.zip').read_bytes(), before)

    def test_version_disagreement_and_invalid_versions_stop_before_build(self):
        for tag in ('v1.3.2', 'v1.3.1-rc.1', 'v1.3.65536', '../bad', 'v0.0.0'):
            with self.subTest(tag=tag):
                self.assertNotEqual(self.prepare(tag).returncode, 0)
                self.assertEqual(list(self.output.iterdir()), [])
        for path, content in (
            ('.github/.release-please-manifest.json', '{}'),
            ('.github/version.txt', '1.3.0'),
            ('changelog.txt', self.changelog.replace('Version: 1.3.1', 'Version: 1.3.2')),
        ):
            with self.subTest(path=path):
                original = (self.root / path).read_text()
                (self.root / path).write_text(content)
                self.assertNotEqual(self.prepare().returncode, 0)
                self.assertEqual(list(self.output.iterdir()), [])
                (self.root / path).write_text(original)

    def test_next_release_uses_new_version_and_its_authored_section(self):
        info = json.loads((self.root / 'info.json').read_text())
        info['version'] = '1.3.2'
        info['date'] = '2026-12-06'
        (self.root / 'info.json').write_text(json.dumps(info))
        (self.root / '.github/.release-please-manifest.json').write_text('{".": "1.3.2"}')
        (self.root / '.github/version.txt').write_text('1.3.2')
        (self.root / 'changelog.txt').write_text(
            '-' * 99 + '\nVersion: 1.3.2\nDate: 2026-12-06\n  Fixes:\n    - Next fix.\n' + self.changelog)
        result = self.prepare('v1.3.2')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.output / 'yi_engines_1.3.2.zip').exists())

    def test_release_branch_finalization_and_refresh(self):
        finalize_step = self.workflow_step('Finalize player notes on the verified release branch')
        finalize_code = '\n'.join(line.split('#', 1)[0] for line in finalize_step.splitlines())
        self.assertIn('python3 tools/release_metadata.py --notes-from "$source"', finalize_code)
        self.assertNotIn('--date', finalize_code)
        self.assertNotIn('previous-changelog', finalize_code)
        self.assertNotIn('date -u', finalize_code)
        self.git('config', 'user.name', 'Release fixture')
        self.git('config', 'user.email', 'release@example.invalid')
        self.git('branch', '-M', 'main')
        info_path = self.root / 'info.json'
        info_path.write_text(json.dumps({**json.loads(info_path.read_text()), 'date': '2026-10-30'}))
        fragment = self.root / 'changelog/unreleased/restore-graphics.txt'
        fragment.parent.mkdir(parents=True)
        fragment.write_text('  Bugfixes:\n    - Restored more graphics.\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'main')
        remote = self.workspace / 'origin.git'
        self.git('init', '-q', '--bare', str(remote))
        self.git('remote', 'add', 'origin', str(remote))
        branch = 'release-please--branches--main'
        runner = self.workspace / 'runner'
        runner.mkdir()
        cli = self.workspace / 'gh'
        cli.write_text(textwrap.dedent(f"""\
            #!{sys.executable}
            import json
            import os
            from pathlib import Path
            import sys

            repo = os.environ['GH_REPO']
            number = os.environ['FIXTURE_PR_NUMBER']
            branch = os.environ['RELEASE_BRANCH']
            list_filters = ['pr', 'list', '--base', 'main', '--head', branch,
                            '--state', 'open', '--label', 'autorelease: pending']
            args = sys.argv[1:]
            if args[:len(list_filters)] == list_filters:
                # A new PR can be absent from the list even after creation.
                if os.environ['PROPOSAL_NUMBER'] == '':
                    print(number)
            elif args == ['api', f'repos/{{repo}}/pulls/{{number}}']:
                reads = Path(os.environ['RUNNER_TEMP']) / 'proposal-reads'
                label_visible = not os.environ['PROPOSAL_NUMBER'] or reads.exists()
                with reads.open('a') as trace:
                    trace.write('read\\n')
                print(json.dumps({{
                    'state': 'open',
                    'base': {{'repo': {{'full_name': repo}}, 'ref': 'main'}},
                    'head': {{'repo': {{'full_name': repo}}, 'ref': branch,
                             'sha': os.environ['RELEASE_HEAD']}},
                    'labels': [{{'name': 'autorelease: pending'}}] if label_visible else [],
                }}))
            else:
                sys.exit(f'Unexpected GitHub request: {{args}}')
            """))
        cli.chmod(0o755)
        wait = self.workspace / 'sleep'
        wait.write_text('#!/bin/sh\n[ "$1" = 5 ]\n')
        wait.chmod(0o755)
        clock = self.workspace / 'frozen-clock'
        clock.mkdir()
        (clock / 'sitecustomize.py').write_text(textwrap.dedent("""\
            import datetime as _datetime
            import os
            _fixed = _datetime.datetime.fromisoformat(os.environ['PREPARATION_INSTANT'])
            _real = _datetime.datetime
            class _Frozen(_real):
                @classmethod
                def now(cls, tz=None):
                    if tz is None:
                        return _fixed.replace(tzinfo=None)
                    return _fixed.astimezone(tz)
            _datetime.datetime = _Frozen
            """))
        env = {
            **os.environ, 'PATH': str(self.workspace) + os.pathsep + os.environ['PATH'],
            'PYTHONPATH': str(clock),
            'RELEASE_BRANCH': branch, 'RUNNER_TEMP': str(runner),
            'GITHUB_OUTPUT': str(runner / 'outputs'), 'GH_REPO': 'fixture/fixture',
        }

        def run_step(name):
            script = textwrap.dedent(self.workflow_step(name).split('        run: |\n', 1)[1])
            result = subprocess.run(
                ['bash', '-e', '-o', 'pipefail', '-c', script], cwd=self.root,
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

        for refresh in (False, True):
            with self.subTest(refresh=refresh):
                # Also exercise recovery with an existing PR and no action output.
                env['FIXTURE_PR_NUMBER'] = '27' if refresh else '42'
                env['PROPOSAL_NUMBER'] = '' if refresh else env['FIXTURE_PR_NUMBER']
                if refresh:
                    # A style commit leaves the generated notes unchanged. The
                    # always-update setting still asks Release Please to rebuild.
                    fragment.unlink()
                    self.git('commit', '-qam', 'style: withdraw the note')
                env['GITHUB_SHA'] = self.git('rev-parse', 'HEAD').decode().strip()
                # 06:30 UTC on 31 Oct is still 30 Oct in Pacific. 07:30 UTC on 2 Nov
                # is still 1 Nov in Pacific. Neither stamp is the UTC day.
                if refresh:
                    env['PREPARATION_INSTANT'] = '2026-11-02T07:30:00+00:00'
                    expected_day = '2026-11-01'
                else:
                    env['PREPARATION_INSTANT'] = '2026-10-31T06:30:00+00:00'
                    expected_day = '2026-10-30'
                self.git('fetch', '-q', 'origin')
                self.git('switch', '-qC', branch)
                info = json.loads(info_path.read_text())
                info_path.write_text(json.dumps({**info, 'version': '1.3.2'}))
                (self.root / '.github/version.txt').write_text('1.3.2\n')
                (self.root / '.github/.release-please-manifest.json').write_text('{".": "1.3.2"}\n')
                self.git('commit', '-qam', 'Release Please version bump')
                env['RELEASE_HEAD'] = self.git('rev-parse', 'HEAD').decode().strip()
                # CI must fail on this intermediate state until the bot finalizes it.
                pending = self.prepare('v1.3.2')
                self.assertNotEqual(pending.returncode, 0)
                self.git('push', '-qf', 'origin', 'main', branch)
                self.git('switch', '-q', 'main')
                path = runner / 'outputs'
                path.write_text('')
                run_step('Finalize player notes on the verified release branch')
                self.assertEqual(path.read_text(), f"head={env['RELEASE_HEAD']}\n")
                env['EXPECTED_HEAD'] = env['RELEASE_HEAD']
                run_step('Push finalized player notes')
                release = runner / 'release-pr'
                final = (release / 'changelog.txt').read_text()
                self.assertTrue(final.endswith(self.changelog))
                self.assertFalse((release / fragment.relative_to(self.root)).exists())
                self.assertIn(f'Version: 1.3.2\nDate: {expected_day}\n', final)
                if refresh:
                    self.assertIn('    - No player-facing changes.\n', final)
                    self.assertNotIn('Restored more graphics.', final)
                else:
                    self.assertIn('    - Restored more graphics.\n', final)
                self.assertEqual(
                    self.git('ls-remote', 'origin', f'refs/heads/{branch}').split()[0],
                    subprocess.check_output(['git', '-C', str(release), 'rev-parse', 'HEAD']).strip(),
                )
                release_info = json.loads(subprocess.check_output(['git', 'show', 'HEAD:info.json'], cwd=release))
                with zipfile.ZipFile(release / 'build/dist/yi_engines_1.3.2.zip') as archive:
                    packaged_info = json.loads(archive.read('yi_engines_1.3.2/info.json'))
                self.git('worktree', 'remove', '--force', str(release))
                if not refresh:
                    self.assertEqual((runner / 'proposal-reads').read_text().splitlines(), ['read', 'read'])
                self.assertEqual(release_info, {**info, 'version': '1.3.2', 'date': expected_day})
                self.assertEqual(packaged_info, release_info)

    def test_placeholder_notes_stop_before_build(self):
        for entry in ('', '   ', '\t'):
            with self.subTest(entry=entry):
                (self.root / 'changelog.txt').write_text(
                    self.changelog.replace('Restored graphics.', entry))
                result = self.prepare()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Newest changelog section must contain entries', result.stderr)
                self.assertEqual(list(self.output.iterdir()), [])

    def test_malformed_newest_section_boundaries_stop_before_build(self):
        separator = '-' * 99 + '\n'
        history = 'Version: 1.3.0\n  Changes:\n    - Old history.\n'
        for boundary in ('', '-' * 98 + '\n', '-' * 100 + '\n', '-' * 99 + ' \n'):
            for current in (self.notes, 'Version: 1.3.1\n  Fixes:\n'):
                for tail in ('', separator + 'Version: 1.2.0\n  Changes:\n    - Older.\n'):
                    with self.subTest(boundary=boundary, current=current, tail=tail):
                        (self.root / 'changelog.txt').write_text(
                            separator + current + boundary + history + tail)
                        result = self.prepare()
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('another Version header', result.stderr)
                        self.assertEqual(list(self.output.iterdir()), [])
        (self.root / 'changelog.txt').write_text(separator + '\n' + self.notes)
        result = self.prepare()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Newest changelog section must match', result.stderr)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_separator_like_entries_and_final_section_are_preserved(self):
        separator = '-' * 99 + '\n'
        notes = self.notes + '    - A divider: ' + separator + '    - Keep this entry too.\n'
        for history in ('', separator + 'Version: 1.3.0\n  Changes:\n    - Old history.\n'):
            with self.subTest(history=history):
                changelog = separator + notes + history
                (self.root / 'changelog.txt').write_text(changelog)
                result = self.prepare()
                self.assertEqual(result.returncode, 0, result.stderr)
                with zipfile.ZipFile(self.output / 'yi_engines_1.3.1.zip') as archive:
                    self.assertEqual(archive.read('yi_engines_1.3.1/changelog.txt').decode(),
                                     changelog)

    def test_repository_release_inputs_preserve_release_contract(self):
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / '.github/release-please-config.json').read_text())
        self.assertIs(config['draft-pull-request'], True)
        self.assertIs(config['draft'], True)
        self.assertIs(config.get('always-update'), True)
        # Exclude all history through the completed 1.3.0 release merge (#9).
        self.assertEqual(config['bootstrap-sha'], '8d777d015e36d93d2757a290c3f3f32a49c11280')
        self.assertEqual(set(config['packages']), {'.'})
        package = config['packages']['.']
        self.assertEqual(package['release-type'], 'simple')
        self.assertEqual(package['initial-version'], '1.3.1')
        self.assertIs(package['include-component-in-tag'], False)
        self.assertEqual(package['changelog-path'], 'docs/CHANGELOG.md')
        self.assertNotIn('skip-changelog', package)
        self.assertEqual(package['version-file'], '.github/version.txt')
        self.assertIn({'type': 'json', 'path': 'info.json', 'jsonpath': '$.version'},
                      package['extra-files'])
        self.assertNotIn('release-as', config)
        self.assertNotIn('release-as', package)
        metadata = json.loads((root / 'tools/release-metadata.json').read_text())
        self.assertEqual(metadata, {'manifest': '.github/.release-please-manifest.json'})
        self.assertEqual(LAYOUT['manifest'], metadata['manifest'])
        self.assertEqual(LAYOUT['timezone'], 'America/Los_Angeles')
        self.assertTrue((root / LAYOUT['manifest']).is_file())
        manifest = json.loads((root / '.github/.release-please-manifest.json').read_text())
        self.assertIsInstance(manifest, dict)
        self.assertIn(set(manifest), (set(), {'.'}))
        version = (root / '.github/version.txt').read_text().strip()
        self.assertEqual(version, json.loads((root / 'info.json').read_text())['version'])
        # Manifest can be empty for bootstrap, or older during abandonment.
        for value in [version, *manifest.values()]:
            self.assertRegex(value, r'^[0-9]+\.[0-9]+\.[0-9]+$')
            self.assertNotEqual(value, '0.0.0')
            self.assertTrue(all(int(part) <= 65535 for part in value.split('.')))
        if manifest:
            self.assertLessEqual(tuple(map(int, manifest['.'].split('.'))),
                                 tuple(map(int, version.split('.'))))

    def test_unpublished_draft_stops_normal_workflow_before_release_please(self):
        # Execute the actual preflight shell with simulated GitHub API output.
        script = textwrap.dedent(self.workflow_step(
            'Require unfinished publication to be resumed first').split('        run: |\n', 1)[1])
        expected_args = [
            'api', 'repos/fixture/fixture/releases', '--paginate', '--jq',
            r'.[] | select(.draft and (.tag_name | test("^v[0-9]+\\.[0-9]+\\.[0-9]+$"))) | .tag_name',
        ]
        cli = self.workspace / 'gh'
        cli.write_text(
            f'#!{sys.executable}\n'
            'import os, sys\n'
            f'if sys.argv[1:] != {expected_args!r}:\n'
            '    sys.exit("Unexpected GitHub API request: " + repr(sys.argv[1:]))\n'
            'sys.stdout.write(os.environ["PENDING_DRAFT"])\n'
            'sys.exit(int(os.environ["API_EXIT"]))\n'
        )
        cli.chmod(0o755)
        for pending, api_exit, expected in (('', 0, 0), ('v1.3.1', 0, 1), ('', 42, 42)):
            with self.subTest(pending=pending, api_exit=api_exit):
                result = subprocess.run(
                    ['bash', '-e', '-o', 'pipefail', '-c', script], capture_output=True, text=True,
                    env={**os.environ, 'PATH': str(self.workspace) + os.pathsep + os.environ['PATH'],
                         'PENDING_DRAFT': pending, 'API_EXIT': str(api_exit),
                         'GH_REPO': 'fixture/fixture'},
                )
                self.assertEqual(result.returncode, expected, result.stderr)
                if pending:
                    self.assertIn('retry_tag: v1.3.1', result.stdout)

    def workflow_step(self, name):
        workflow = (Path(__file__).resolve().parents[1] /
                    '.github/workflows/release-please.yml').read_text()
        return workflow.split('      - name: ' + name + '\n', 1)[1].split('\n      - ', 1)[0]

    def test_build_does_not_inherit_release_token(self):
        workflow = (Path(__file__).resolve().parents[1] /
                    '.github/workflows/release-please.yml').read_text()
        # Workflow/job env applies to every step; build must not receive secrets.
        for scope in (workflow.split('    steps:', 1)[0],
                      self.workflow_step('Build and validate the release')):
            self.assertNotIn('GH_TOKEN:', scope)
            self.assertNotIn('secrets.', scope)
            self.assertNotIn('github.token', scope)
        for name in ('Require unfinished publication to be resumed first',
                     'Locate the unpublished release commit',
                     'Attach the installable mod and publish'):
            self.assertIn('          GH_TOKEN: ${{ secrets.RELEASE_PLEASE_TOKEN }}',
                          self.workflow_step(name).split('        run:', 1)[0])

    def test_publication_rechecks_remote_state_before_each_write(self):
        script = textwrap.dedent(self.workflow_step(
            'Attach the installable mod and publish').split('        run: |\n', 1)[1])
        sha = 'a' * 40
        draft = {'isDraft': True, 'tagName': 'v1.3.1', 'targetCommitish': sha}
        dist = self.root / 'build/dist'
        dist.mkdir(parents=True)
        for name in ('yi_engines_1.3.1.zip', 'SHA256SUMS'):
            (dist / name).touch()
        calls = self.workspace / 'calls.json'
        cli = self.workspace / 'gh'
        cli.write_text(f'#!{sys.executable}\n' + textwrap.dedent('''\
            import json, os, pathlib, sys
            log = pathlib.Path(os.environ['CALLS'])
            calls = json.loads(log.read_text())
            args = sys.argv[1:]
            if args == ['api', 'repos/fixture/fixture/git/matching-refs/tags/v1.3.1']:
                state = json.loads(os.environ['TAG_REFS'])[calls.count('refs')]
                if isinstance(state, int):
                    sys.exit(state)
                print(json.dumps(state))
                log.write_text(json.dumps(calls + ['refs']))
                sys.exit(0)
            if args == ['api', 'repos/fixture/fixture/commits/refs/tags/v1.3.1', '--jq', '.sha']:
                state = json.loads(os.environ['TAG_COMMITS'])[calls.count('commit')]
                if isinstance(state, int):
                    sys.exit(state)
                print(state)
                log.write_text(json.dumps(calls + ['commit']))
                sys.exit(0)
            expected = {
                'view': ['release', 'view', 'v1.3.1', '--json', 'isDraft,targetCommitish,tagName'],
                'upload': ['release', 'upload', 'v1.3.1', 'build/dist/yi_engines_1.3.1.zip',
                           'build/dist/SHA256SUMS', '--clobber'],
                'edit': ['release', 'edit', 'v1.3.1', '--draft=false'],
            }
            if len(args) < 2 or args != expected.get(args[1]):
                sys.exit('Unexpected gh request: ' + repr(args))
            if args[1] == 'view':
                state = json.loads(os.environ['STATES'])[calls.count('view')]
                if isinstance(state, int):
                    sys.exit(state)
                print(json.dumps(state))
            calls.append(args[1])
            log.write_text(json.dumps(calls))
            '''))
        cli.chmod(0o755)
        cases = [([draft, draft], ['view', 'refs', 'upload', 'view', 'refs', 'edit'], 0)]
        for changed in ({**draft, 'isDraft': False}, {**draft, 'targetCommitish': 'b' * 40},
                        {**draft, 'tagName': 'v1.3.2'}, 42):
            cases.append(([changed], [] if changed == 42 else ['view'], 42 if changed == 42 else 1))
            cases.append(([draft, changed], ['view', 'refs', 'upload'] + ([] if changed == 42 else ['view']),
                          42 if changed == 42 else 1))
        # A missing tag is normal for drafts. Prefix matches must not count.
        prefix = [{'ref': 'refs/tags/v1.3.10'}]
        matching = [{'ref': 'refs/tags/v1.3.1', 'object': {'type': 'commit', 'sha': sha}}]
        annotated = [{'ref': 'refs/tags/v1.3.1', 'object': {'type': 'tag', 'sha': 'c' * 40}}]
        tag_cases = [([prefix, prefix], [], ['view', 'refs', 'upload', 'view', 'refs', 'edit'], 0)]
        for refs in (matching, annotated):
            tag_cases.extend([
                ([refs, refs], [sha, sha], ['view', 'refs', 'commit', 'upload', 'view', 'refs', 'commit', 'edit'], 0),
                ([refs], ['b' * 40], ['view', 'refs', 'commit'], 1),
                ([[], refs], ['b' * 40], ['view', 'refs', 'upload', 'view', 'refs', 'commit'], 1),
                ([refs], [42], ['view', 'refs'], 42),
            ])
        tag_cases.extend([([42], [], ['view'], 42), ([[], 42], [], ['view', 'refs', 'upload', 'view'], 42)])
        all_cases = [(states, [[], []], [], calls, code) for states, calls, code in cases]
        all_cases += [([draft, draft], refs, commits, calls, code)
                      for refs, commits, calls, code in tag_cases]
        for states, refs, commits, expected_calls, expected_exit in all_cases:
            with self.subTest(states=states, refs=refs, commits=commits):
                calls.write_text('[]')
                result = subprocess.run(
                    ['bash', '-e', '-o', 'pipefail', '-c', script], cwd=self.root,
                    capture_output=True, text=True,
                    env={**os.environ, 'PATH': str(self.workspace) + os.pathsep + os.environ['PATH'],
                         'TAG': 'v1.3.1', 'RELEASE_SHA': sha, 'RUNNER_TEMP': str(self.workspace),
                         'CALLS': str(calls), 'STATES': json.dumps(states), 'GH_REPO': 'fixture/fixture',
                         'TAG_REFS': json.dumps(refs), 'TAG_COMMITS': json.dumps(commits)},
                )
                self.assertEqual(result.returncode, expected_exit, result.stderr)
                self.assertEqual(json.loads(calls.read_text()), expected_calls)

    def test_note_copy_keeps_a_non_ascii_fragment_name(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/release-please.yml').read_text()
        self.assertIn('git ls-tree -r -z "$GITHUB_SHA" -- changelog/unreleased', workflow)
        self.assertNotIn('git ls-tree -r "$GITHUB_SHA" -- changelog/unreleased', workflow)
        self.assertIn('changelog/unreleased/README.md | changelog/unreleased/.gitkeep', workflow)
        step = self.workflow_step('Finalize player notes on the verified release branch')
        start = '          notes="$RUNNER_TEMP/player-notes"\n'
        script = textwrap.dedent(
            start + step.split(start, 1)[1].split('          source="$notes"\n', 1)[0] + '          source="$notes"\n')
        notes_dir = self.root / 'changelog' / 'unreleased'
        notes_dir.mkdir(parents=True)
        (notes_dir / 'café.txt').write_text('  Info:\n    - Café note.\n')
        executable = notes_dir / 'run.txt'
        executable.write_text('  Info:\n    - Executable note.\n')
        executable.chmod(0o755)
        (notes_dir / 'README.md').write_text('not a player note\n')
        (notes_dir / '.gitkeep').write_text('\n')
        self.git('config', 'user.name', 'Release fixture')
        self.git('config', 'user.email', 'release@example.invalid')
        self.git('add', '.')
        self.git('commit', '-qm', 'notes')
        sha = self.git('rev-parse', 'HEAD').decode().strip()
        quoted = subprocess.check_output(
            ['git', '-c', 'core.quotepath=true', 'ls-tree', '-r', sha, '--', 'changelog/unreleased'],
            cwd=self.root, text=True)
        self.assertIn('\\303\\251', quoted)
        self.assertIn('100755 blob', quoted)
        runner = self.workspace / 'runner-notes'
        runner.mkdir()
        env = {
            **os.environ, 'GITHUB_SHA': sha, 'RUNNER_TEMP': str(runner),
            'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.quotePath', 'GIT_CONFIG_VALUE_0': 'true',
        }
        result = subprocess.run(
            ['bash', '-e', '-c', script + 'printf %s "$source"\n'],
            cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        copied = Path(result.stdout.strip()) / 'changelog' / 'unreleased'
        self.assertEqual((copied / 'café.txt').read_text(), '  Info:\n    - Café note.\n')
        copied_exec = copied / 'run.txt'
        self.assertEqual(copied_exec.read_text(), '  Info:\n    - Executable note.\n')
        self.assertEqual(copied_exec.stat().st_mode & 0o111, 0)
        self.assertFalse((copied / 'README.md').exists())
        self.assertFalse((copied / '.gitkeep').exists())
        wrapper = self.workspace / 'git-wrappers'
        wrapper.mkdir()
        stub = wrapper / 'git'
        stub.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = ls-tree ]; then exit 128; fi\n'
            'PATH="${PATH#*:}"\n'
            'exec git "$@"\n')
        stub.chmod(0o755)
        failed = subprocess.run(
            ['bash', '-e', '-c', script + 'printf %s "$source"\n'],
            cwd=self.root, capture_output=True, text=True,
            env={**env, 'PATH': str(wrapper) + os.pathsep + env['PATH']})
        self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
        self.assertIn('git ls-tree failed', failed.stderr)
        self.assertNotIn('player-notes', failed.stdout)


class ReleaseDateStamp(unittest.TestCase):
    """Refresh dates for the pending release. These fail while the first UTC day is kept."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.history = SEPARATOR + 'Version: 0.1.0\nDate: 2020-01-15\n  Info:\n    - First release.\n'
        self.write_release('0.1.1')
        self.source = self.note_source('  Bugfixes:\n    - Keep delivered cargo.\n')

    def write_release(self, version, info_date=None):
        info = {'name': 'example-mod', 'version': version, 'title': 'Example', 'author': 'tester'}
        if info_date is not None:
            info['date'] = info_date
        (self.root / 'info.json').write_text(json.dumps(info, indent=2) + '\n')
        github = self.root / '.github'
        github.mkdir(exist_ok=True)
        (github / 'version.txt').write_text(version + '\n')
        manifest = self.root / LAYOUT['manifest']
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text('{ ".": "' + version + '" }\n')
        (self.root / 'changelog.txt').write_text(self.history)

    def note_source(self, fragment):
        source = self.root / 'main-notes'
        notes = source / 'changelog' / 'unreleased'
        notes.mkdir(parents=True, exist_ok=True)
        (source / 'changelog.txt').write_text(self.history)
        (notes / 'fix.txt').write_text(fragment)
        (notes / 'README.md').write_text('not a player note\n')
        (notes / '.gitkeep').write_text('\n')
        return source

    def pending_and_history(self):
        text = (self.root / 'changelog.txt').read_text()
        pending, marker, older = text.partition(SEPARATOR + 'Version: 0.1.0\n')
        self.assertEqual(marker, SEPARATOR + 'Version: 0.1.0\n')
        return pending, older

    def test_later_refresh_overwrites_pending_date_in_changelog_and_info(self):
        finalize(self.root, '2026-11-04', self.source)
        finalize(self.root, '2026-11-20', self.source)
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-11-20\n', pending)
        self.assertNotIn('Date: 2026-11-04', pending)
        self.assertNotIn('not a player note', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')
        info = json.loads((self.root / 'info.json').read_text())
        self.assertEqual(info['date'], '2026-11-20')
        self.assertEqual(info['name'], 'example-mod')
        self.assertEqual(info['version'], '0.1.1')

    def test_older_sections_keep_their_dates_when_the_pending_day_changes(self):
        legacy = SEPARATOR + 'Version: 0.1.0\nDate: 30. 10. 2026\n  Info:\n    - First release.\n'
        self.history = legacy
        self.write_release('0.1.1')
        self.source = self.note_source('  Bugfixes:\n    - Keep delivered cargo.\n')
        finalize(self.root, '2026-11-04', self.source)
        before = (self.root / 'changelog.txt').read_text().split(SEPARATOR + 'Version: 0.1.0\n', 1)[1]
        finalize(self.root, '2031-02-03', self.source)
        text = (self.root / 'changelog.txt').read_text()
        pending, older = text.partition(SEPARATOR + 'Version: 0.1.0\n')[0], text.split(
            SEPARATOR + 'Version: 0.1.0\n', 1)[1]
        self.assertEqual(older, before)
        self.assertIn('Date: 2031-02-03\n', pending)
        self.assertNotIn('2031-02-03', older)
        self.assertIn('Date: 30. 10. 2026\n', older)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2031-02-03')

    def test_refresh_keeps_existing_info_json_indentation(self):
        four = json.dumps(
            {'name': 'example-mod', 'version': '0.1.1', 'title': 'Example', 'author': 'tester'},
            indent=4,
        ) + '\n'
        (self.root / 'info.json').write_text(four)
        finalize(self.root, '2026-11-04', self.source)
        written = (self.root / 'info.json').read_text()
        self.assertIn('\n    "date": "2026-11-04"', written)
        self.assertEqual(written, json.dumps(json.loads(written), indent=4, ensure_ascii=False) + '\n')
        # A retry with no explicit day drops a non-ISO date and keeps that indent.
        legacy = (SEPARATOR + 'Version: 0.1.1\nDate: 30. 10. 2026\n  Info:\n'
                  '    - No player-facing changes.\n' + self.history)
        (self.root / 'changelog.txt').write_text(legacy)
        finalize(self.root)
        cleared = (self.root / 'info.json').read_text()
        self.assertNotIn('"date"', cleared)
        self.assertEqual(cleared, json.dumps(json.loads(cleared), indent=4, ensure_ascii=False) + '\n')
        self.assertIn('Date: 30. 10. 2026\n', (self.root / 'changelog.txt').read_text())
        # An explicit day replaces that pending date and keeps the same indent.
        finalize(self.root, '2026-12-01')
        stamped = (self.root / 'info.json').read_text()
        self.assertIn('\n    "date": "2026-12-01"', stamped)
        self.assertEqual(stamped, json.dumps(json.loads(stamped), indent=4, ensure_ascii=False) + '\n')
        self.assertIn('Date: 2026-12-01\n', (self.root / 'changelog.txt').read_text())
        # A file with no indent gets the two-space default.
        (self.root / 'info.json').write_text(
            '{"name": "example-mod", "version": "0.1.1", "title": "Example", "author": "tester"}\n')
        (self.root / 'changelog.txt').write_text(self.history)
        finalize(self.root, '2026-11-04', self.source)
        defaulted = (self.root / 'info.json').read_text()
        self.assertTrue(defaulted.startswith('{\n  "name"'))
        self.assertIn('\n  "date": "2026-11-04"', defaulted)
        tabbed = json.dumps(
            {'name': 'example-mod', 'version': '0.1.1', 'title': 'Example', 'author': 'tester'},
            indent='\t',
        ) + '\n'
        (self.root / 'info.json').write_text(tabbed)
        (self.root / 'changelog.txt').write_text(self.history)
        finalize(self.root, '2026-11-04', self.source)
        tabbed_out = (self.root / 'info.json').read_text()
        self.assertIn('\n\t"date": "2026-11-04"', tabbed_out)
        self.assertEqual(tabbed_out, json.dumps(json.loads(tabbed_out), indent='\t', ensure_ascii=False) + '\n')

    def test_refresh_keeps_crlf_history_bytes(self):
        history = self.history.replace('\n', '\r\n')
        (self.root / 'changelog.txt').write_bytes(history.encode())
        (self.source / 'changelog.txt').write_bytes(history.encode())
        finalize(self.root, '2026-11-04', self.source)
        written = (self.root / 'changelog.txt').read_bytes()
        newer, older = written.split(b'Version: 0.1.0\r\n', 1)
        self.assertIn(b'Version: 0.1.1\nDate: 2026-11-04\n', newer)
        self.assertEqual(older, b'Date: 2020-01-15\r\n  Info:\r\n    - First release.\r\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-11-04')
        # A later refresh of an already-prepared CRLF checkout leaves those bytes alone.
        prepared = written
        finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_bytes(), prepared)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-11-04')
        whole = (
            SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
            '    - No player-facing changes.\n' + self.history
        ).replace('\n', '\r\n').encode()
        (self.root / 'changelog.txt').write_bytes(whole)
        finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_bytes(), whole)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-11-04')

    def test_info_json_gains_date_when_the_key_is_missing(self):
        info = json.loads((self.root / 'info.json').read_text())
        self.assertNotIn('date', info)
        finalize(self.root, '2026-11-04', self.source)
        stamped = json.loads((self.root / 'info.json').read_text())
        self.assertEqual(list(stamped), ['name', 'version', 'date', 'title', 'author'])
        self.assertEqual(stamped['date'], '2026-11-04')
        self.assertEqual(stamped['title'], 'Example')
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-11-04\n', pending)
        self.assertIn('Date: 2020-01-15\n', older)

    def test_local_retry_rejects_invalid_notes_before_updating_info(self):
        self.write_release('0.1.1', info_date='2020-01-15')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Kept. \n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        before_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'whitespace'):
            finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_text(), text)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)

    def test_local_retry_copies_the_prepared_date_into_info_json(self):
        finalize(self.root, '2026-11-04', self.source)
        changelog = (self.root / 'changelog.txt').read_text()
        info = json.loads((self.root / 'info.json').read_text())
        del info['date']
        (self.root / 'info.json').write_text(json.dumps(info, indent=2) + '\n')
        finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_text(), changelog)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-11-04')
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-11-04\n', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')

    def test_local_retry_strips_blank_date_preserves_crlf_history(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        crlf_older = (SEPARATOR + 'Version: 0.1.0\r\nDate: 2020-01-15\r\n  Info:\r\n'
                      '    - First release.\r\n')
        text = (SEPARATOR + 'Version: 0.1.1\nDate:\n  Info:\n    - Pending.\n' + crlf_older)
        (self.root / 'changelog.txt').write_text(text)
        finalize(self.root)
        raw = (self.root / 'changelog.txt').read_bytes()
        self.assertNotIn('date', json.loads((self.root / 'info.json').read_text()))
        self.assertNotIn(b'Date:', raw.split(SEPARATOR.encode() + b'Version: 0.1.1', 1)[0])
        self.assertIn(b'\r\n', raw.split(SEPARATOR.encode() + b'Version: 0.1.0', 1)[1])

    def test_local_retry_rejects_unspaced_date_header(self):
        self.write_release('0.1.1')
        text = (SEPARATOR + 'Version: 0.1.1\nDate:2026-11-04\n  Info:\n'
                '    - Kept.\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        with self.assertRaisesRegex(ValueError, 'Stable release date header must use'):
            finalize(self.root)

    def test_local_retry_keeps_a_legacy_changelog_date(self):
        for legacy in ('03. 02. 2031', '20310203', '2031-02-31'):
            with self.subTest(legacy=legacy):
                self.write_release('0.1.1')
                text = (SEPARATOR + 'Version: 0.1.1\nDate: ' + legacy
                        + '\n  Info:\n    - No player-facing changes.\n' + self.history)
                (self.root / 'changelog.txt').write_text(text)
                finalize(self.root)
                self.assertEqual((self.root / 'changelog.txt').read_text(), text)
                self.assertNotIn('date', json.loads((self.root / 'info.json').read_text()))
                if legacy == '2031-02-31':
                    with self.assertRaisesRegex(ValueError, 'not a real calendar day'):
                        package_metadata(self.root)
                    continue
                info, notes = package_metadata(self.root)
                self.assertNotIn('date', info)
                self.assertIn('Date: ' + legacy, notes)

    def test_injected_clock_stamps_the_pacific_day(self):
        from release_metadata import pacific_today
        # 07:30 UTC is still the previous evening in Pacific in winter (PST).
        # 06:30 UTC is still the previous evening in summer (PDT).
        winter = datetime(2026, 12, 8, 7, 30, tzinfo=timezone.utc)
        summer = datetime(2026, 7, 4, 6, 30, tzinfo=timezone.utc)
        self.assertEqual(pacific_today(winter), '2026-12-07')
        self.assertEqual(pacific_today(summer), '2026-07-03')
        finalize(self.root, source=self.source, now=winter)
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-12-07\n', pending)
        self.assertNotIn('2026-12-08', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')

    def test_metadata_files_are_replaced_atomically(self):
        finalize(self.root, '2026-11-04', self.source)
        info_path = self.root / 'info.json'
        changelog_path = self.root / 'changelog.txt'
        replaced = []
        real_replace = os.replace

        def record(src, dst):
            replaced.append(Path(dst).name)
            real_replace(src, dst)

        with patch('release_metadata.os.replace', side_effect=record):
            finalize(self.root, '2026-11-20', self.source)
        self.assertEqual(replaced, ['changelog.txt', 'info.json'])
        self.assertFalse(any(name.startswith('.changelog.txt.') or name.startswith('.info.json.')
                             for name in os.listdir(self.root)))

        before_info = info_path.read_text()
        before_changelog = changelog_path.read_text()
        with patch('release_metadata.os.replace', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                finalize(self.root, '2026-12-01', self.source)
        self.assertEqual(info_path.read_text(), before_info)
        self.assertEqual(changelog_path.read_text(), before_changelog)
        self.assertFalse(any(name.startswith('.changelog.txt.') or name.startswith('.info.json.')
                             for name in os.listdir(self.root)))

        # The changelog replace can succeed and the info.json replace still fail.
        calls = {'n': 0}

        def fail_info_replace(src, dst):
            calls['n'] += 1
            if Path(dst).name == 'info.json':
                raise OSError('disk full')
            real_replace(src, dst)

        with patch('release_metadata.os.replace', side_effect=fail_info_replace):
            with self.assertRaises(OSError):
                finalize(self.root, '2026-12-01', self.source)
        self.assertGreaterEqual(calls['n'], 2)
        self.assertEqual(info_path.read_text(), before_info)
        self.assertEqual(changelog_path.read_text(), before_changelog)
        self.assertFalse(any(name.startswith('.changelog.txt.') or name.startswith('.info.json.')
                             for name in os.listdir(self.root)))

        info = json.loads(before_info)
        del info['date']
        info_path.write_text(json.dumps(info, indent=2) + '\n')
        with patch('release_metadata.os.replace', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                finalize(self.root, '2030-01-01')
        self.assertNotIn('date', json.loads(info_path.read_text()))
        self.assertEqual(changelog_path.read_text(), before_changelog)

        self.write_release('0.1.1', info_date='2020-01-15')
        legacy = (SEPARATOR + 'Version: 0.1.1\nDate: 03. 02. 2031\n  Info:\n'
                  '    - No player-facing changes.\n' + self.history)
        changelog_path.write_text(legacy)
        with patch('release_metadata.os.replace', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                finalize(self.root, '2026-12-01')
        self.assertEqual(json.loads(info_path.read_text())['date'], '2020-01-15')
        self.assertEqual(changelog_path.read_text(), legacy)

    def test_atomic_replace_keeps_existing_permissions(self):
        info_path = self.root / 'info.json'
        changelog_path = self.root / 'changelog.txt'
        os.chmod(info_path, 0o600)
        os.chmod(changelog_path, 0o600)
        finalize(self.root, '2026-11-04', self.source)
        self.assertEqual(info_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(changelog_path.stat().st_mode & 0o777, 0o600)
        finalize(self.root, '2026-11-20', self.source)
        self.assertEqual(info_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(changelog_path.stat().st_mode & 0o777, 0o600)

    def test_local_retry_clears_a_stale_info_date_without_a_copyable_day(self):
        cases = (
            ('missing', ''),
            ('dotted', 'Date: 03. 02. 2031\n'),
            ('compact', 'Date: 20310203\n'),
            ('impossible', 'Date: 2031-02-31\n'),
        )
        for name, date_line in cases:
            with self.subTest(name=name):
                self.write_release('0.1.1', info_date='2020-01-15')
                text = (SEPARATOR + 'Version: 0.1.1\n' + date_line
                        + '  Info:\n    - No player-facing changes.\n' + self.history)
                (self.root / 'changelog.txt').write_text(text)
                with self.assertRaisesRegex(ValueError, 'date'):
                    package_metadata(self.root)
                finalize(self.root)
                self.assertEqual((self.root / 'changelog.txt').read_text(), text)
                self.assertNotIn('date', json.loads((self.root / 'info.json').read_text()))
                if name in {'missing', 'impossible'}:
                    with self.assertRaisesRegex(ValueError, 'date'):
                        package_metadata(self.root)
                    continue
                packaged, notes = package_metadata(self.root)
                self.assertNotIn('date', packaged)
                self.assertIn(date_line.strip(), notes)

    def test_stable_package_requires_a_matching_info_date(self):
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - No player-facing changes.\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        with self.assertRaisesRegex(ValueError, 'date'):
            package_metadata(self.root)
        info = json.loads((self.root / 'info.json').read_text())
        info['date'] = '2026-11-04'
        (self.root / 'info.json').write_text(json.dumps(info, indent=2) + '\n')
        packaged, notes = package_metadata(self.root)
        self.assertEqual(packaged['date'], '2026-11-04')
        self.assertIn('Date: 2026-11-04\n', notes)
        plain = {'name': 'example-mod', 'version': '0.1.1'}
        with self.assertRaisesRegex(ValueError, 'no date'):
            require_stable_dates(plain, SEPARATOR + 'Version: 0.1.1\n  Info:\n    - No player-facing changes.\n')
        with self.assertRaisesRegex(ValueError, 'not a real calendar day'):
            require_stable_dates(plain, SEPARATOR + 'Version: 0.1.1\nDate: 2026-02-30\n  Info:\n    - Kept.\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog date'):
            require_stable_dates(
                {'name': 'example-mod', 'version': '0.1.1', 'date': '2026-11-04'},
                SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\nDate: 2026-02-30\n  Info:\n    - Kept.\n')
        require_stable_dates(plain, SEPARATOR + 'Version: 0.1.1\nDate: 06. 12. 2026\n  Info:\n    - Kept.\n')
        require_stable_dates(
            {**plain, 'date': '2026-12-06'},
            SEPARATOR + 'Version: 0.1.1\nDate: 2026-12-06\n  Info:\n    - Kept.\n')
        info['date'] = '1999-01-01'
        (self.root / 'info.json').write_text(json.dumps(info, indent=2) + '\n')
        with self.assertRaisesRegex(ValueError, 'date'):
            package_metadata(self.root)

    def test_omitted_date_follows_the_configured_timezone(self):
        layout = {**LAYOUT, 'timezone': 'Europe/Berlin'}
        # 07:30 UTC is 08:30 in Berlin and still the previous evening in Los Angeles.
        instant = datetime(2026, 12, 8, 7, 30, tzinfo=timezone.utc)
        finalize(self.root, source=self.source, now=instant, layout=layout)
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-12-08\n', pending)
        self.assertNotIn('Date: 2026-12-07', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-08')
        finalize(self.root, '2026-01-02', self.source, now=instant, layout=layout)
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-01-02\n', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-01-02')

    def test_prepare_job_uses_the_pacific_day_and_commits_info_json(self):
        workflow = (Path(__file__).resolve().parents[1] /
                    '.github/workflows/release-please.yml').read_text()
        command = None
        for line in workflow.splitlines():
            code = line.split('#', 1)[0].strip()
            if 'release_metadata.py' not in code:
                continue
            self.assertIsNone(command)
            command = code
        self.assertEqual(command, 'python3 tools/release_metadata.py --notes-from "$source"')
        self.assertNotIn('--date', command)
        self.assertNotIn('date -u', workflow)
        self.assertNotIn('--previous-changelog', workflow)
        docs = (Path(__file__).resolve().parents[1] / 'docs/releases.md').read_text()
        self.assertIn('The release workflow does not pass a date', docs)
        clock = self.root / 'frozen-clock'
        clock.mkdir()
        (clock / 'sitecustomize.py').write_text(
            'import datetime as _datetime\n'
            '_fixed = _datetime.datetime(2026, 12, 8, 7, 30, tzinfo=_datetime.timezone.utc)\n'
            '_real_datetime = _datetime.datetime\n'
            'class _Frozen(_real_datetime):\n'
            '    @classmethod\n'
            '    def now(cls, tz=None):\n'
            '        if tz is None:\n'
            '            return _fixed.replace(tzinfo=None)\n'
            '        return _fixed.astimezone(tz)\n'
            '_datetime.datetime = _Frozen\n')
        env = os.environ.copy()
        env['source'] = str(self.source)
        env['root'] = str(self.root)
        env['PYTHONPATH'] = str(clock) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
        repo = Path(__file__).resolve().parents[1]
        result = subprocess.run(['bash', '-c', command + ' --root "$root"'], cwd=repo, env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-12-07\n', pending)
        self.assertNotIn('2026-12-08', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        step = workflow.split('          python3 tools/release_metadata.py --notes-from "$source"\n', 1)[1]
        self.assertIn('git add -u', step.split('python3 tools/prepare_release.py', 1)[0])

    def test_cli_stamps_an_injected_pacific_instant(self):
        script = Path(__file__).resolve().with_name('release_metadata.py')
        result = subprocess.run(
            [sys.executable, str(script), '--root', str(self.root), '--notes-from', str(self.source),
             '--now', '2026-12-08T07:30:00+00:00'],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-12-07\n', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')

    def test_path_config_lets_another_repo_keep_its_layout(self):
        from release_metadata import DEFAULT_CONFIG
        root = self.root / 'other'
        root.mkdir()
        info = root / 'mod' / 'info.json'
        info.parent.mkdir()
        info.write_text(json.dumps({'name': 'other-mod', 'version': '1.2.0', 'title': 'Other', 'author': 'tester'},
                                   indent=2) + '\n')
        (root / 'release').mkdir()
        (root / 'release' / 'version.txt').write_text('1.2.0\n')
        (root / 'release' / 'manifest.json').write_text('{ ".": "1.2.0" }\n')
        history = SEPARATOR + 'Version: 1.1.0\nDate: 2019-05-05\n  Info:\n    - Previous.\n'
        (root / 'player').mkdir()
        (root / 'player' / 'changelog.txt').write_text(history)
        source = root / 'from-main'
        (source / 'player' / 'unreleased').mkdir(parents=True)
        (source / 'player' / 'changelog.txt').write_text(history)
        (source / 'player' / 'unreleased' / 'fix.txt').write_text('  Bugfixes:\n    - Port the notes.\n')
        layout = {**DEFAULT_CONFIG, 'info': 'mod/info.json', 'changelog': 'player/changelog.txt',
                  'notes': 'player/unreleased', 'version_file': 'release/version.txt',
                  'manifest': 'release/manifest.json'}
        finalize(root, '2026-11-20', source, layout=layout)
        text = (root / 'player' / 'changelog.txt').read_text()
        self.assertIn('Date: 2026-11-20\n', text)
        self.assertIn('Date: 2019-05-05\n', text)
        self.assertEqual(json.loads(info.read_text())['date'], '2026-11-20')
        self.assertFalse((root / 'info.json').exists())

    def test_same_version_refresh_stamps_pending_date_and_folds_fragments(self):
        older = SEPARATOR + 'Version: 0.1.0\nDate: 30. 10. 2026\n  Info:\n    - First release.\n'
        current = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Changes:\n'
                   '    - Existing note.\n' + older)
        self.history = current
        self.write_release('0.1.1', info_date='2026-10-09')
        self.source = self.note_source('  Changes:\n    - Added from a fragment.\n')
        finalize(self.root, '2026-12-07', self.source)
        text = (self.root / 'changelog.txt').read_text()
        pending, marker, kept = text.partition(SEPARATOR + 'Version: 0.1.0\n')
        self.assertEqual(marker, SEPARATOR + 'Version: 0.1.0\n')
        self.assertIn('Version: 0.1.1\nDate: 2026-12-07\n', pending)
        self.assertNotIn('2026-10-09', pending)
        self.assertIn('    - Existing note.\n', pending)
        self.assertIn('    - Added from a fragment.\n', pending)
        self.assertNotIn('not a player note', pending)
        self.assertEqual(kept, 'Date: 30. 10. 2026\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        finalize(self.root, '2026-12-08', self.source)
        again = (self.root / 'changelog.txt').read_text()
        pending, _, kept = again.partition(SEPARATOR + 'Version: 0.1.0\n')
        self.assertIn('Date: 2026-12-08\n', pending)
        self.assertNotIn('Date: 2026-12-07', pending)
        self.assertEqual(again.count('Added from a fragment.'), 1)
        self.assertEqual(kept, 'Date: 30. 10. 2026\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-08')

    def test_local_finalize_leaves_a_published_section_and_its_fragments(self):
        older = self.history
        current = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Changes:\n'
                   '    - Existing note.\n' + older)
        self.history = current
        self.write_release('0.1.1', info_date='2026-10-09')
        notes = self.root / 'changelog' / 'unreleased'
        notes.mkdir(parents=True)
        fragment = notes / 'fix.txt'
        fragment.write_text('  Bugfixes:\n    - Next release note.\n')
        (notes / 'README.md').write_text('not a player note\n')
        before = (self.root / 'changelog.txt').read_text()
        before_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Release version must be newer than the published changelog'):
            finalize(self.root, '2026-12-07')
        self.assertEqual((self.root / 'changelog.txt').read_text(), before)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)
        self.assertEqual(fragment.read_text(), '  Bugfixes:\n    - Next release note.\n')
        self.assertTrue((notes / 'README.md').is_file())
        # --notes-from is the pending-release context. The same files fold there.
        self.source = self.note_source('  Bugfixes:\n    - Added from a fragment.\n')
        finalize(self.root, '2026-12-07', self.source)
        text = (self.root / 'changelog.txt').read_text()
        self.assertIn('Version: 0.1.1\nDate: 2026-12-07\n', text)
        self.assertIn('    - Existing note.\n', text)
        self.assertIn('    - Added from a fragment.\n', text)
        self.assertNotIn('Next release note.', text)
        self.assertTrue(text.endswith(older))
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')

    def test_same_version_refresh_checks_source_info_against_its_section(self):
        older = SEPARATOR + 'Version: 0.1.0\nDate: 2020-01-15\n  Info:\n    - First release.\n'
        current = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Changes:\n'
                   '    - Existing note.\n' + older)
        self.history = current
        self.write_release('0.1.1', info_date='2026-10-09')
        self.source = self.note_source('  Bugfixes:\n    - Added from a fragment.\n')
        (self.source / 'info.json').write_text(json.dumps({
            'name': 'example-mod', 'version': '0.1.1', 'title': 'Example', 'author': 'tester',
            'date': '2026-10-09',
        }) + '\n')
        finalize(self.root, '2026-12-07', self.source)
        self.assertIn('    - Added from a fragment.\n', (self.root / 'changelog.txt').read_text())
        self.write_release('0.1.1', info_date='2026-10-09')
        (self.source / 'info.json').write_text(json.dumps({
            'name': 'example-mod', 'version': '0.1.2', 'title': 'Example', 'author': 'tester',
        }) + '\n')
        before = (self.root / 'changelog.txt').read_text()
        before_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Newest changelog section must match the release version'):
            finalize(self.root, '2026-12-07', self.source)
        self.assertEqual((self.root / 'changelog.txt').read_text(), before)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)
        self.assertTrue((self.source / 'changelog' / 'unreleased' / 'fix.txt').is_file())

    def test_same_version_refresh_drops_the_no_changes_placeholder(self):
        older = (SEPARATOR + 'Version: 0.1.0\nDate: 2020-01-15\n  Info:\n'
                 '    - No player-facing changes.\n')
        current = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Info:\n'
                   '    - No player-facing changes.\n    - Keep this info.\n' + older)
        self.history = current
        self.write_release('0.1.1', info_date='2026-10-09')
        self.source = self.note_source('  Bugfixes:\n    - Added from a fragment.\n')
        finalize(self.root, '2026-12-07', self.source)
        text = (self.root / 'changelog.txt').read_text()
        pending = text[:-len(older)]
        self.assertNotIn('No player-facing changes.', pending)
        self.assertIn('    - Keep this info.\n', pending)
        self.assertIn('    - Added from a fragment.\n', pending)
        self.assertTrue(text.endswith(older))
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        # No new fragment: the placeholder stays, including in an older section.
        self.history = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Info:\n'
                        '    - No player-facing changes.\n' + older)
        self.write_release('0.1.1', info_date='2026-10-09')
        bare = self.root / 'no-fragments'
        (bare / 'changelog' / 'unreleased').mkdir(parents=True)
        (bare / 'changelog.txt').write_text(self.history)
        (bare / 'changelog' / 'unreleased' / 'README.md').write_text('not a player note\n')
        finalize(self.root, '2026-12-08', bare)
        kept = (self.root / 'changelog.txt').read_text()
        self.assertEqual(kept.count('No player-facing changes.'), 2)
        self.assertTrue(kept.endswith(older))
        self.assertNotIn('Bugfixes:', kept)
        self.assertIn('Date: 2026-12-08\n', kept)

    def test_same_version_refresh_keeps_crlf_older_bytes(self):
        older = (SEPARATOR + 'Version: 0.1.0\nDate: 2016-10-23\n  Info:\n'
                 '    - still the published sentence\n').replace('\n', '\r\n').encode()
        current = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Changes:\n'
                   '    - Existing note.\n').encode() + older
        self.write_release('0.1.1', info_date='2026-10-09')
        self.source = self.note_source('  Bugfixes:\n    - Added from a fragment.\n')
        (self.root / 'changelog.txt').write_bytes(current)
        (self.source / 'changelog.txt').write_bytes(current)
        finalize(self.root, '2026-12-07', self.source)
        written = (self.root / 'changelog.txt').read_bytes()
        self.assertTrue(written.endswith(older), written)
        pending = written[:-len(older)]
        self.assertIn(b'Version: 0.1.1\nDate: 2026-12-07\n', pending)
        self.assertIn(b'    - Existing note.\n', pending)
        self.assertIn(b'    - Added from a fragment.\n', pending)
        self.assertNotIn(b'2016-10-23', pending)

    def test_stamping_the_committed_changelog_changes_only_the_pending_date(self):
        import re
        from release_metadata import _section_slice, stamp_current_section
        # The newest section's version and date are whatever is committed.
        # Published history stays in the untouched suffix. Do not pin either.
        original = (Path(__file__).resolve().parents[1] / 'changelog.txt').read_text()
        head, older = _section_slice(original)
        day = '2031-02-03'
        current = re.search(r'(?m)^Date:[^\r\n]*', head)
        self.assertIsNotNone(current)
        # A real release dated on the sentinel day must still be able to prove the stamp moved.
        if current.group(0) == f'Date: {day}':
            day = '2031-02-04'
        stamped = stamp_current_section(original, None, day)
        self.assertTrue(stamped.endswith(older))
        pending = stamped[:-len(older)] if older else stamped
        match = re.search(r'(?m)^Date:[^\r\n]*', head)
        self.assertIsNotNone(match)
        self.assertNotEqual(match.group(0), f'Date: {day}')
        self.assertEqual(pending, head[:match.start()] + f'Date: {day}' + head[match.end():])
        version = re.search(r'(?m)^Version:[^\r\n]*', head)
        self.assertIsNotNone(version)
        self.assertIn(version.group(0), pending)
        info = json.loads((Path(__file__).resolve().parents[1] / 'info.json').read_text())
        require_stable_dates(info, original)

    def test_explicit_date_overrides_a_prepared_section_without_notes(self):
        finalize(self.root, '2026-11-04', self.source)
        kept = (self.root / 'changelog.txt').read_text()
        finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_text(), kept)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-11-04')
        finalize(self.root, '2026-12-01')
        pending, older = self.pending_and_history()
        self.assertIn('Date: 2026-12-01\n', pending)
        self.assertNotIn('Date: 2026-11-04', pending)
        self.assertEqual(older, 'Date: 2020-01-15\n  Info:\n    - First release.\n')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-01')

    def test_separator_like_entry_is_not_a_section_boundary(self):
        from release_metadata import stamp_current_section
        divider = '    - A divider: ' + ('-' * 99) + '\n'
        older = SEPARATOR + 'Version: 0.1.0\nDate: 2020-01-15\n  Info:\n    - First release.\n'
        current = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Changes:\n'
                   + divider + '    - Keep this entry too.\n' + older)
        stamped = stamp_current_section(current, '  Bugfixes:\n    - Added from a fragment.\n', '2026-12-07')
        self.assertIn(divider, stamped)
        self.assertIn('    - Keep this entry too.\n', stamped)
        self.assertIn('    - Added from a fragment.\n', stamped)
        self.assertTrue(stamped.endswith(older))
        info = {'name': 'example-mod', 'version': '0.1.1', 'date': '2026-12-07'}
        require_stable_dates(info, stamped)
        self.history = current
        self.write_release('0.1.1', info_date='2026-10-09')
        self.source = self.note_source('  Bugfixes:\n    - Added from a fragment.\n')
        (self.root / 'changelog.txt').write_text(current)
        (self.source / 'changelog.txt').write_text(current)
        finalize(self.root, '2026-12-07', self.source)
        written = (self.root / 'changelog.txt').read_text()
        self.assertIn(divider, written)
        self.assertIn('    - Keep this entry too.\n', written)
        self.assertTrue(written.endswith(older))

    def test_shared_continuation_is_not_a_duplicate_entry(self):
        from changelog import collect
        from release_metadata import stamp_current_section
        shared = '      in the same building.\n'
        first = self.root / 'one.txt'
        second = self.root / 'two.txt'
        first.write_text('  Changes:\n    - First recipe.\n' + shared)
        second.write_text('  Changes:\n    - Second recipe.\n' + shared)
        text = collect([first, second])
        self.assertIn('    - First recipe.\n', text)
        self.assertIn('    - Second recipe.\n', text)
        self.assertEqual(text.count(shared), 2)
        first.write_text('  Changes:\n    - Same recipe.\n' + shared)
        second.write_text('  Changes:\n    - Same recipe.\n' + shared)
        with self.assertRaises(ValueError):
            collect([first, second])
        current = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Changes:\n'
                   '    - First recipe.\n' + shared
                   + SEPARATOR + 'Version: 0.1.0\nDate: 2020-01-15\n  Info:\n    - Old.\n')
        stamped = stamp_current_section(
            current, '  Changes:\n    - Second recipe.\n' + shared, '2026-12-07')
        self.assertEqual(stamped.count(shared), 2)
        self.assertIn('    - Second recipe.\n', stamped)
        from release_metadata import validate_notes
        accepted = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-12-07\n  Changes:\n'
                    '    - First recipe.\n' + shared
                    + '    - Second recipe.\n' + shared
                    + SEPARATOR + 'Version: 0.1.0\nDate: 2020-01-15\n  Info:\n    - Old.\n')
        validate_notes(accepted, '0.1.1')
        duplicated = accepted.replace('    - Second recipe.\n', '    - First recipe.\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog entry'):
            validate_notes(duplicated, '0.1.1')
        source = self.root / 'shared-source'
        notes = source / 'changelog' / 'unreleased'
        notes.mkdir(parents=True)
        (source / 'changelog.txt').write_text(self.history)
        (notes / 'one.txt').write_text('  Changes:\n    - First recipe.\n' + shared)
        (notes / 'two.txt').write_text('  Changes:\n    - Second recipe.\n' + shared)
        finalize(self.root, '2026-12-07', source)
        written = (self.root / 'changelog.txt').read_text()
        self.assertEqual(written.count(shared), 2)
        self.assertIn('    - First recipe.\n', written)
        self.assertIn('    - Second recipe.\n', written)
        (notes / 'one.txt').write_text('  Changes:\n    - Same recipe.\n' + shared)
        (notes / 'two.txt').write_text('  Changes:\n    - Same recipe.\n' + shared)
        before = (self.root / 'changelog.txt').read_text()
        before_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog line'):
            finalize(self.root, '2026-12-08', source)
        self.assertEqual((self.root / 'changelog.txt').read_text(), before)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)

    def test_crlf_pending_section_keeps_its_line_endings(self):
        from release_metadata import stamp_current_section
        older = (SEPARATOR + 'Version: 0.1.0\nDate: 2016-10-23\n  Info:\n    - Old.\n').replace('\n', '\r\n')
        head = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-10-09\n  Changes:\n'
                '    - Existing note.\n\n').replace('\n', '\r\n')
        stamped = stamp_current_section(head + older, None, '2026-12-07')
        self.assertTrue(stamped.endswith(older))
        pending = stamped[:-len(older)]
        self.assertIn('Date: 2026-12-07\r\n', pending)
        self.assertIn('    - Existing note.\r\n', pending)
        self.assertTrue(pending.endswith('\r\n\r\n'))
        folded = stamp_current_section(head + older, '  Bugfixes:\n    - Added.\n', '2026-12-07')
        self.assertTrue(folded.endswith(older))
        self.assertIn('    - Existing note.\n', folded)
        self.assertIn('    - Added.\n', folded)
        self.assertIn('\n\n' + older, folded)
        bare = head.replace('Date: 2026-10-09', 'Date:2026-10-09')
        replaced = stamp_current_section(bare + older, None, '2026-12-07')
        self.assertEqual(replaced[:-len(older)].count('Date:'), 1)
        self.assertIn('Date: 2026-12-07\r\n', replaced)

    def test_dangling_unreleased_symlink_is_rejected(self):
        from release_metadata import fragment_files
        link = self.root / 'changelog' / 'unreleased'
        link.parent.mkdir()
        link.symlink_to(self.root / 'missing-notes')
        with self.assertRaisesRegex(ValueError, 'changelog/unreleased must be a directory'):
            fragment_files(link)

    def test_stale_release_branch_skips_finalize_without_failing(self):
        workflow = (Path(__file__).resolve().parents[1] /
                    '.github/workflows/release-please.yml').read_text()
        step = workflow.split('      - name: Finalize player notes on the verified release branch\n', 1)[1]
        step = step.split('\n      - name:', 1)[0]
        self.assertIn('if git merge-base --is-ancestor "$GITHUB_SHA" "$head"; then', step)
        self.assertNotRegex(step, r'(?m)^          git merge-base --is-ancestor')
        docs = (Path(__file__).resolve().parents[1] / 'docs/releases.md').read_text()
        self.assertIn('`"always-update": true`', docs)
        self.assertIn('branch onto that main commit', docs)
        self.assertIn('removes the placeholder', docs)
        start = 'if git merge-base --is-ancestor "$GITHUB_SHA" "$head"; then\n'
        guard = start + step.split(start, 1)[1].split('\n          fi\n', 1)[0] + '\nfi\n'
        git_dir = self.root / 'bin'
        git_dir.mkdir()
        git = git_dir / 'git'
        git.write_text('#!/bin/sh\nexit "$GIT_EXIT"\n')
        git.chmod(0o755)
        env = {**os.environ, 'PATH': str(git_dir) + os.pathsep + os.environ['PATH'],
               'GITHUB_SHA': 'a' * 40, 'head': 'b' * 40, 'number': '11', 'GIT_EXIT': '1'}
        stale = subprocess.run(['bash', '-e', '-c', guard + 'echo continued\n'],
                               capture_output=True, text=True, env=env)
        self.assertEqual(stale.returncode, 0, stale.stderr)
        self.assertIn('not based on this main commit', stale.stdout)
        self.assertNotIn('continued', stale.stdout)
        env['GIT_EXIT'] = '0'
        fresh = subprocess.run(['bash', '-e', '-c', guard + 'echo continued\n'],
                               capture_output=True, text=True, env=env)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertIn('continued', fresh.stdout)
        self.assertNotIn('not based on this main commit', fresh.stdout)
        env['GIT_EXIT'] = '128'
        broken = subprocess.run(['bash', '-e', '-c', guard + 'echo continued\n'],
                                capture_output=True, text=True, env=env)
        self.assertNotEqual(broken.returncode, 0)
        self.assertIn('git merge-base exited 128', broken.stdout)
        self.assertNotIn('continued', broken.stdout)
        self.assertNotIn('not based on this main commit', broken.stdout)
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/release-please.yml').read_text()
        self.assertNotIn('ls-remote --exit-code origin refs/heads/main | cut', workflow)
        self.assertEqual(workflow.count('main="$(read_main_tip)"'), 3)

        def workflow_step(name):
            return workflow.split('      - name: ' + name + '\n', 1)[1].split('\n      - ', 1)[0]

        finalize_step = workflow_step('Finalize player notes on the verified release branch')
        push_step = workflow_step('Push finalized player notes')
        self.assertEqual(finalize_step.count('main="$(read_main_tip)"'), 2)
        self.assertLess(
            finalize_step.rindex('main="$(read_main_tip)"'),
            finalize_step.index('git ls-tree -r -z "$GITHUB_SHA" -- changelog/unreleased'),
        )
        self.assertLess(
            finalize_step.index('git ls-tree -r -z "$GITHUB_SHA" -- changelog/unreleased'),
            finalize_step.index('python3 tools/release_metadata.py --notes-from "$source"'),
        )
        self.assertIn('main="$(read_main_tip)"', push_step)

        def workflow_comparisons(step):
            function_at = step.index('          read_main_tip() {')
            function_tail = step[function_at:]
            function_end = function_tail.find('\n          }\n')
            self.assertGreaterEqual(function_end, 0)
            function = '\n'.join(
                line[10:] for line in function_tail[:function_end + len('\n          }\n')].splitlines()) + '\n'
            checks = []
            marker = '          main="$(read_main_tip)"\n'
            start = 0
            while True:
                index = step.find(marker, start)
                if index < 0:
                    break
                tail = step[index:]
                end = tail.find('\n          fi\n')
                self.assertGreaterEqual(end, 0)
                chunk = tail[:end + len('\n          fi\n')]
                checks.append('\n'.join(line[10:] for line in chunk.splitlines()) + '\n')
                start = index + len(marker)
            self.assertGreaterEqual(len(checks), 1)
            return [function + check for check in checks]

        probe = git_dir / 'git'
        probe.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = ls-remote ]; then\n'
            '  if [ -n "$LS_REMOTE_STATUS" ]; then exit "$LS_REMOTE_STATUS"; fi\n'
            '  printf "%s\\trefs/heads/main\\n" "$LS_REMOTE_SHA"\n'
            '  exit 0\n'
            'fi\n'
            'exit 0\n')
        probe.chmod(0o755)
        env['GITHUB_SHA'] = 'a' * 40
        for step in (finalize_step, push_step):
            for script in workflow_comparisons(step):
                failed = subprocess.run(
                    ['bash', '-e', '-c', script], capture_output=True, text=True,
                    env={**env, 'LS_REMOTE_STATUS': '2'})
                self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
                self.assertNotIn('Main advanced', failed.stdout)
                self.assertIn('git ls-remote failed', failed.stderr)
                stale = subprocess.run(
                    ['bash', '-e', '-c', script + 'echo continued\n'],
                    capture_output=True, text=True,
                    env={**env, 'LS_REMOTE_STATUS': '', 'LS_REMOTE_SHA': 'b' * 40})
                self.assertEqual(stale.returncode, 0, stale.stderr)
                self.assertIn('Main advanced', stale.stdout)
                self.assertNotIn('continued', stale.stdout)
                current = subprocess.run(
                    ['bash', '-e', '-c', script + 'echo continued\n'],
                    capture_output=True, text=True,
                    env={**env, 'LS_REMOTE_STATUS': '', 'LS_REMOTE_SHA': 'a' * 40})
                self.assertEqual(current.returncode, 0, current.stderr)
                self.assertIn('continued', current.stdout)
                self.assertNotIn('Main advanced', current.stdout)

    def test_abandonment_rolls_version_and_date_back_with_the_section(self):
        published = SEPARATOR + 'Version: 0.5.1\nDate: 2026-10-09\n  Info:\n    - Published.\n'
        docs = (Path(__file__).resolve().parents[1] / 'docs/releases.md').read_text()
        self.assertIn('newest section that remains', docs)
        self.assertIn('merged tree should contain none', docs)
        self.assertIn('Leave every fragment on `main`', docs)
        self.history = published
        self.write_release('0.5.2', info_date='2026-12-01')
        (self.root / 'changelog.txt').write_text(published)
        with self.assertRaisesRegex(ValueError, 'info.json date does not match the newest changelog section'):
            require_stable_dates(json.loads((self.root / 'info.json').read_text()),
                                 (self.root / 'changelog.txt').read_text())
        self.write_release('0.5.1', info_date='2026-10-09')
        require_stable_dates(json.loads((self.root / 'info.json').read_text()),
                             (self.root / 'changelog.txt').read_text())
        self.assertEqual((self.root / '.github/version.txt').read_text().strip(), '0.5.1')
        first = SEPARATOR + 'Version: 0.5.0\nDate: 2026-10-09\n  Info:\n    - First release.\n'
        self.history = first
        self.write_release('0.5.0', info_date='2026-10-09')
        (self.root / '.github/.release-please-manifest.json').write_text('{}\n')
        require_stable_dates(json.loads((self.root / 'info.json').read_text()), first)
        self.assertEqual((self.root / '.github/version.txt').read_text().strip(), '0.5.0')
        self.history = published
        source = self.note_source('  Bugfixes:\n    - Corrected note.\n')
        (source / 'info.json').write_text(json.dumps({
            'name': 'example-mod', 'version': '0.5.1', 'title': 'Example',
            'author': 'tester', 'date': '2026-10-09',
        }) + '\n')
        split = self.root / 'split-main'
        shutil.copytree(source, split)
        (split / 'info.json').write_text(json.dumps({
            'name': 'example-mod', 'version': '0.5.2', 'title': 'Example',
            'author': 'tester', 'date': '2026-12-01',
        }) + '\n')
        self.write_release('0.6.0')
        with self.assertRaisesRegex(ValueError, 'Newest changelog section must match the release version'):
            finalize(self.root, '2026-12-07', split)
        self.assertNotIn('Version: 0.6.0\n', (self.root / 'changelog.txt').read_text())
        finalize(self.root, '2026-12-07', source)
        text = (self.root / 'changelog.txt').read_text()
        self.assertTrue(text.startswith(SEPARATOR + 'Version: 0.6.0\nDate: 2026-12-07\n'))
        self.assertIn('    - Corrected note.\n', text)
        self.assertIn(published, text)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-07')
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['version'], '0.6.0')

    def test_published_history_is_not_relinted(self):
        from release_metadata import validate_notes
        original = (Path(__file__).resolve().parents[1] / 'changelog.txt').read_text()
        assembled = (SEPARATOR + 'Version: 9.9.9\nDate: 2031-02-04\n  Info:\n'
                     '    - Pending note.\n' + original)
        validate_notes(assembled, '9.9.9')
        bad = assembled.replace('    - Pending note.\n', '    - Pending note. \n', 1)
        with self.assertRaisesRegex(ValueError, 'whitespace'):
            validate_notes(bad, '9.9.9')
        empty = assembled.replace('  Info:\n    - Pending note.\n', '  Info:\n  Changes:\n    - Pending note.\n', 1)
        with self.assertRaisesRegex(ValueError, 'category has no entry'):
            validate_notes(empty, '9.9.9')

    def test_finalize_checks_notes_before_writing_or_deleting_fragments(self):
        notes = self.root / 'changelog' / 'unreleased'
        notes.mkdir(parents=True)
        fragment = notes / 'fix.txt'
        fragment.write_text('  Bugfixes:\n    - Still here.\n')
        before = (self.root / 'changelog.txt').read_text()
        before_info = (self.root / 'info.json').read_text()
        with patch('release_metadata.validate_notes', side_effect=ValueError('Invalid changelog line')):
            with self.assertRaisesRegex(ValueError, 'Invalid changelog line'):
                finalize(self.root, '2026-12-07', self.source)
        self.assertEqual((self.root / 'changelog.txt').read_text(), before)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)
        self.assertEqual(fragment.read_text(), '  Bugfixes:\n    - Still here.\n')
        self.assertTrue((self.source / 'changelog' / 'unreleased' / 'fix.txt').is_file())

    def test_bad_pending_section_is_not_restamped(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Kept. \n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        before_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'whitespace'):
            finalize(self.root, '2026-12-01')
        self.assertEqual((self.root / 'changelog.txt').read_text(), text)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)

    def test_finalize_keeps_legacy_history_bytes(self):
        legacy = (SEPARATOR + 'Version: 0.1.0\nDate: 30. 10. 2026\n  Info:\n    - First release.\n'
                  + SEPARATOR + 'Version: 0.1.02\nDate: 8. 10. 2026\n  Fixes:\n'
                  '    - Belt mining times reduced to match vanilla \n')
        self.history = legacy
        self.write_release('0.2.0')
        self.source = self.note_source('  Bugfixes:\n    - Keep delivered cargo.\n')
        finalize(self.root, '2026-12-07', self.source)
        text = (self.root / 'changelog.txt').read_text()
        self.assertTrue(text.startswith(SEPARATOR + 'Version: 0.2.0\nDate: 2026-12-07\n'))
        self.assertTrue(text.endswith(legacy), text)

    def _git_commit(self):
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        subprocess.run(['git', 'config', 'user.name', 'Release fixture'], cwd=self.root, check=True)
        subprocess.run(['git', 'config', 'user.email', 'release@example.invalid'], cwd=self.root, check=True)
        subprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', 'init'], cwd=self.root, check=True)

    def test_date_restamp_refuses_a_released_tag(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Pending.\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        self._git_commit()
        before_info = (self.root / 'info.json').read_text()
        finalize(self.root, '2026-12-01')
        self.assertIn('Date: 2026-12-01\n', (self.root / 'changelog.txt').read_text())
        (self.root / 'changelog.txt').write_text(text)
        (self.root / 'info.json').write_text(before_info)
        subprocess.run(['git', 'tag', 'v0.1.1'], cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, 'Release tag v0.1.1 already exists'):
            finalize(self.root, '2031-04-05')
        self.assertEqual((self.root / 'changelog.txt').read_text(), text)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)
        finalize(self.root)
        self.assertEqual((self.root / 'changelog.txt').read_text(), text)
        subprocess.run(['git', 'tag', 'v0.1.10'], cwd=self.root, check=True)
        subprocess.run(['git', 'tag', '-d', 'v0.1.1'], cwd=self.root, check=True, capture_output=True)
        finalize(self.root, '2026-12-08')
        self.assertIn('Date: 2026-12-08\n', (self.root / 'changelog.txt').read_text())

    def test_date_restamp_refuses_a_tag_on_origin(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Pending.\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        self._git_commit()
        remote = self.root / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
        subprocess.run(['git', 'remote', 'add', 'origin', str(remote)], cwd=self.root, check=True)
        subprocess.run(['git', 'tag', 'v0.1.1'], cwd=self.root, check=True)
        subprocess.run(['git', 'push', '-q', 'origin', 'v0.1.1'], cwd=self.root, check=True)
        subprocess.run(['git', 'tag', '-d', 'v0.1.1'], cwd=self.root, check=True, capture_output=True)
        before_info = (self.root / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'exists on origin'):
            finalize(self.root, '2026-12-01')
        self.assertEqual((self.root / 'changelog.txt').read_text(), text)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)
        subprocess.run(['git', 'remote', 'set-url', 'origin', str(self.root / 'missing.git')],
                       cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, 'Could not check origin for release tag v0.1.1'):
            finalize(self.root, '2026-12-01')
        self.assertEqual((self.root / 'changelog.txt').read_text(), text)
        self.assertEqual((self.root / 'info.json').read_text(), before_info)

    def test_date_restamp_uses_the_release_please_tag_format(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Pending.\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        config = {
            'packages': {
                '.': {'include-component-in-tag': True, 'component': 'yi_engines'},
            },
        }
        (self.root / '.github' / 'release-please-config.json').write_text(json.dumps(config) + '\n')
        self._git_commit()
        subprocess.run(['git', 'tag', 'v0.1.1'], cwd=self.root, check=True)
        finalize(self.root, '2026-12-01')
        self.assertIn('Date: 2026-12-01\n', (self.root / 'changelog.txt').read_text())
        (self.root / 'changelog.txt').write_text(text)
        subprocess.run(['git', 'tag', 'yi_engines-v0.1.1'], cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, 'Release tag yi_engines-v0.1.1 already exists'):
            finalize(self.root, '2031-04-05')
        self.assertIn('Date: 2026-11-04\n', (self.root / 'changelog.txt').read_text())

    def test_blank_date_line_counts_as_missing_for_stable_packages(self):
        text = (SEPARATOR + 'Version: 0.1.1\nDate:   \n  Info:\n'
                '    - Kept.\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        with self.assertRaisesRegex(ValueError, 'no date'):
            require_stable_dates({'name': 'example-mod', 'version': '0.1.1'}, text)
        spaced = text.replace('Date:   \n', 'Date: \n')
        with self.assertRaisesRegex(ValueError, 'no date'):
            require_stable_dates({'name': 'example-mod', 'version': '0.1.1'}, spaced)

    def test_unspaced_duplicate_date_is_rejected(self):
        from release_metadata import validate_notes
        text = (SEPARATOR + 'Version: 0.1.1\nDate:2026-11-04\nDate: 2026-12-01\n  Info:\n'
                '    - Kept.\n' + self.history)
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog date'):
            validate_notes(text, '0.1.1')

    def test_local_retry_rejects_a_newest_section_without_entries(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        with self.assertRaisesRegex(ValueError, 'must contain entries'):
            finalize(self.root)

    def test_linked_worktree_local_tag_blocks_date_restamp(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Pending.\n' + self.history)
        (self.root / 'changelog.txt').write_text(text)
        self._git_commit()
        subprocess.run(['git', 'add', '-A'], cwd=self.root, check=True)
        subprocess.run(['git', 'commit', '-q', '--amend', '--no-edit'], cwd=self.root, check=True)
        worktree = self.root.parent / 'linked-wt'
        subprocess.run(
            ['git', 'worktree', 'add', '-q', str(worktree), '-b', 'player-notes'],
            cwd=self.root, check=True)
        self.addCleanup(
            lambda: subprocess.run(
                ['git', 'worktree', 'remove', '-f', str(worktree)],
                cwd=self.root, check=False, capture_output=True))
        subprocess.run(['git', 'tag', 'v0.1.1'], cwd=self.root, check=True)
        before_changelog = (worktree / 'changelog.txt').read_text()
        before_info = (worktree / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Release tag v0.1.1 already exists'):
            finalize(worktree, '2031-04-05')
        self.assertEqual((worktree / 'changelog.txt').read_text(), before_changelog)
        self.assertEqual((worktree / 'info.json').read_text(), before_info)

    def test_nested_root_checks_release_tags(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        nested = self.root / 'mod'
        nested.mkdir()
        for name in ('info.json', 'changelog.txt'):
            shutil.copy2(self.root / name, nested / name)
        nested_github = nested / '.github'
        nested_github.mkdir()
        for name in ('version.txt', '.release-please-manifest.json'):
            shutil.copy2(self.root / '.github' / name, nested_github / name)
        self._git_commit()
        subprocess.run(['git', 'tag', 'v0.1.1'], cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, 'Release tag v0.1.1 already exists'):
            finalize(nested, '2031-04-05')

    def test_nested_root_uses_release_please_package_path_for_tags(self):
        config = {
            'include-component-in-tag': True,
            'packages': {
                'mod': {'component': 'nested_mod', 'include-component-in-tag': True},
            },
        }
        (self.root / '.github').mkdir(exist_ok=True)
        (self.root / '.github' / 'release-please-config.json').write_text(json.dumps(config) + '\n')
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Pending.\n' + self.history)
        nested = self.root / 'mod'
        nested.mkdir()
        (nested / 'info.json').write_text((self.root / 'info.json').read_text())
        (nested / 'changelog.txt').write_text(text)
        nested_github = nested / '.github'
        nested_github.mkdir()
        for name in ('version.txt', '.release-please-manifest.json'):
            shutil.copy2(self.root / '.github' / name, nested_github / name)
        self._git_commit()
        subprocess.run(['git', 'tag', 'nested_mod-v0.1.1'], cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, 'Release tag nested_mod-v0.1.1 already exists'):
            finalize(nested, '2031-04-05')

    def test_nested_root_uses_checkout_release_please_tag_format(self):
        config = {
            'include-component-in-tag': True,
            'packages': {'.': {'component': 'yi_engines'}},
        }
        (self.root / '.github').mkdir(exist_ok=True)
        (self.root / '.github' / 'release-please-config.json').write_text(json.dumps(config) + '\n')
        self.write_release('0.1.1', info_date='2026-11-04')
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n'
                '    - Pending.\n' + self.history)
        nested = self.root / 'mod'
        nested.mkdir()
        (nested / 'info.json').write_text((self.root / 'info.json').read_text())
        (nested / 'changelog.txt').write_text(text)
        nested_github = nested / '.github'
        nested_github.mkdir()
        for name in ('version.txt', '.release-please-manifest.json'):
            shutil.copy2(self.root / '.github' / name, nested_github / name)
        self._git_commit()
        subprocess.run(['git', 'tag', 'yi_engines-v0.1.1'], cwd=self.root, check=True)
        before_info = (nested / 'info.json').read_text()
        with self.assertRaisesRegex(ValueError, 'Release tag yi_engines-v0.1.1 already exists'):
            finalize(nested, '2031-04-05')
        self.assertEqual((nested / 'changelog.txt').read_text(), text)
        self.assertEqual((nested / 'info.json').read_text(), before_info)

    def test_blank_date_header_allows_fragment_fold(self):
        from release_metadata import stamp_current_section
        current = (SEPARATOR + 'Version: 0.1.1\nDate:   \n  Info:\n'
                   '    - Existing note.\n' + self.history)
        folded = stamp_current_section(current, '  Bugfixes:\n    - Added.\n', '2026-12-07')
        self.assertIn('Date: 2026-12-07\n', folded)
        self.assertIn('    - Added.\n', folded)
        self.assertIn('    - Existing note.\n', folded)

    def test_stable_packaging_rejects_a_second_date_header(self):
        text = (SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\nDate: 2026-12-01\n  Info:\n'
                '    - Kept.\n' + self.history)
        with self.assertRaisesRegex(ValueError, 'Duplicate changelog date'):
            require_stable_dates({'name': 'example-mod', 'version': '0.1.1', 'date': '2026-11-04'}, text)

    def test_unreadable_parent_git_refuses_nested_restamp(self):
        from release_metadata import _assert_date_may_restamp
        nested = self.root / 'mod'
        nested.mkdir()
        with patch('release_metadata._git_metadata_on_path', return_value=True):
            from release_metadata import _GitRun
            with patch('release_metadata._git', return_value=_GitRun(
                    ('git',), 128, '', 'fatal: not a git repository')):
                with self.assertRaisesRegex(ValueError, 'Could not read this checkout as a git work tree'):
                    _assert_date_may_restamp(nested, '0.1.1')

    def test_date_restamp_requires_git(self):
        self.write_release('0.1.1', info_date='2026-11-04')
        (self.root / 'changelog.txt').write_text(
            SEPARATOR + 'Version: 0.1.1\nDate: 2026-11-04\n  Info:\n    - Pending.\n' + self.history)
        with patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}):
            with patch('release_metadata.shutil.which', return_value=None):
                with self.assertRaisesRegex(ValueError, 'git is required'):
                    finalize(self.root, '2026-12-01')

    def test_origin_lookup_uses_a_timeout(self):
        from release_metadata import _git
        from release_metadata import _GitRun
        with patch('release_metadata.subprocess.run') as run:
            run.return_value = _GitRun((), 0, '', '')
            _git(self.root, 'ls-remote', '--exit-code', 'origin', 'refs/tags/v0.0.1', timeout=30)
            self.assertEqual(run.call_args.kwargs['timeout'], 30)

    def test_origin_tag_lookup_timeout_is_controlled(self):
        from release_metadata import _GitRun, _assert_date_may_restamp, _git
        self._git_commit()
        with patch('release_metadata._git') as git_mock:
            def side_effect(root, *args, timeout=None):
                if args[:2] == ('ls-remote', '--exit-code'):
                    return _GitRun((), 124, '', 'timed out')
                return _git(root, *args, timeout=timeout)
            git_mock.side_effect = side_effect
            with patch('release_metadata._origin_configured', return_value=True):
                with self.assertRaisesRegex(ValueError, 'Could not check origin for release tag'):
                    _assert_date_may_restamp(self.root, '9.9.9')

    def test_release_tag_honors_top_level_include_component_in_tag(self):
        config = {
            'include-component-in-tag': True,
            'packages': {'.': {'component': 'yi_engines'}},
        }
        (self.root / '.github').mkdir(exist_ok=True)
        (self.root / '.github' / 'release-please-config.json').write_text(json.dumps(config) + '\n')
        from release_metadata import _release_tag_name
        self.assertEqual(_release_tag_name(self.root, '1.2.3'), 'yi_engines-v1.2.3')

    def test_workflow_superseded_gate_skips_only_player_note_prep(self):
        workflow = (Path(__file__).resolve().parents[1] /
                    '.github/workflows/release-please.yml').read_text()
        self.assertIn('Skip normal runs superseded on main', workflow)
        self.assertIn('gh api "repos/$GH_REPO/git/ref/heads/main" --jq .object.sha', workflow)
        release_marker = '      - uses: googleapis/release-please-action@'
        release_step = release_marker + workflow.split(release_marker, 1)[1].split('\n      - name:', 1)[0]
        self.assertIn("if: inputs.retry_tag == ''", release_step)
        self.assertNotIn('superseded', release_step)
        self.assertRegex(
            workflow,
            r'name: Checkout main for player notes\n'
            r'        if: inputs\.retry_tag != \'\' \|\| steps\.main_run\.outputs\.superseded != \'true\'',
        )
        propose_step = release_marker + workflow.split(release_marker, 2)[2].split('\n      - name:', 1)[0]
        self.assertRegex(
            propose_step,
            r"if: inputs\.retry_tag != '' \|\| steps\.main_run\.outputs\.superseded != 'true'",
        )


class FragmentGrammarTests(unittest.TestCase):
    def test_trailing_empty_category_is_rejected(self):
        from changelog import entries
        with self.assertRaisesRegex(ValueError, 'empty category Changes'):
            list(entries('  Info:\n    - Kept.\n  Changes:\n', 'trailing.txt'))


if __name__ == '__main__':
    unittest.main()
