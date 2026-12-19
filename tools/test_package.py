#!/usr/bin/env python3
"""Exercise package source boundaries through the real builder and validator."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

# Match the script's sibling imports under unittest discovery, too.
with patch.object(sys, 'path', [str(Path(__file__).resolve().parent), *sys.path]):
    import package

ROOT = Path(__file__).resolve().parents[1]


class PackageSourceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='yuoki-package-')
        self.addCleanup(self.directory.cleanup)
        self.workspace = Path(self.directory.name)
        self.root = self.workspace / 'checkout'
        self.root.mkdir()
        (self.root / 'tools').mkdir()
        shutil.copy(ROOT / '.bun-version', self.root)
        for name in ('changelog.py', 'package.py', 'write-zip.mjs', 'validate_package.py', 'release_metadata.py',
                     'release-metadata.json'):
            shutil.copy(ROOT / 'tools' / name, self.root / 'tools' / name)
        self.sources = {
            'info.json': json.dumps({
                'name': 'yi_engines', 'version': '1.2.9', 'date': '2026-12-06', 'title': 'yi_engines',
                'author': 'Fixture', 'factorio_version': '2.0', 'dependencies': ['base >= 2.0.42'],
            }),
            'LICENSE.md': 'fixture license and acknowledgments\n',
            'changelog.txt': '-' * 99 + '\nVersion: 1.2.9\nDate: 2026-12-06\n  Changes:\n    - Published notes.\n',
        }
        for name in ('data.lua', 'data-updates.lua', 'data-final-fixes.lua', 'settings.lua'):
            self.sources[name] = 'return true\n'
        for name, content in self.sources.items():
            (self.root / name).write_text(content)
        self.git('init', '-q')
        self.git('add', '.')
        self.output = self.workspace / 'dist'
        self.output.mkdir()

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root)

    def tool(self, name):
        return subprocess.run([
            sys.executable, str(self.root / 'tools' / name), '--output', str(self.output)
        ], cwd=self.root, capture_output=True, text=True)

    def assert_source_rejected(self, file):
        built = self.tool('package.py')
        archive = self.output / 'yi_engines_1.2.9.zip'
        with self.subTest(tool='builder'):
            self.assertNotEqual(built.returncode, 0, built.stdout)
            if archive.exists():
                with zipfile.ZipFile(archive) as package:
                    self.assertNotIn('yi_engines_1.2.9/' + file, package.namelist())
        # Independently challenge the validator with a forged archive that
        # matches the tracked fixture and its source bytes, including the attack.
        with zipfile.ZipFile(archive, 'w') as package:
            for name in self.sources:
                package.writestr('yi_engines_1.2.9/' + name, (self.root / name).read_bytes())
        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        (self.output / 'SHA256SUMS').write_text(f'{checksum}  {archive.name}\n')
        validated = self.tool('validate_package.py')
        with self.subTest(tool='validator'):
            self.assertNotEqual(validated.returncode, 0, validated.stdout)

    def test_missing_bun_explains_prerequisite(self):
        with patch.object(package, 'ROOT', self.root), patch('shutil.which', return_value=None):
            with self.assertRaisesRegex(SystemExit, 'Install Bun'):
                package.pack(self.output)

    def test_archive_is_independent_of_host_deflate(self):
        # Model another valid encoder using uncompressed DEFLATE blocks.
        compress = zlib.compressobj

        def alternate(level, *args, **kwargs):
            return compress(0, *args, **kwargs)

        with patch.object(package, 'ROOT', self.root):
            original = package.pack(self.output).read_bytes()
            with patch.object(zlib, 'compressobj', alternate):
                self.assertEqual(package.pack(self.output).read_bytes(), original)

    def test_checksum_write_failure_preserves_previous_package(self):
        with patch.object(package, 'ROOT', self.root):
            target = package.pack(self.output)
            before = target.read_bytes()
            checksum = (self.output / 'SHA256SUMS').read_bytes()
            (self.root / 'data.lua').write_bytes(b'-- updated')
            with patch.object(Path, 'write_text', side_effect=OSError('disk full')):
                with self.assertRaisesRegex(OSError, 'disk full'):
                    package.pack(self.output)
            self.assertEqual(target.read_bytes(), before)
            self.assertEqual((self.output / 'SHA256SUMS').read_bytes(), checksum)

    def test_failed_writer_preserves_previous_package(self):
        first = self.tool('package.py')
        self.assertEqual(first.returncode, 0, first.stderr)
        previous = {file.name: file.read_bytes() for file in self.output.iterdir()}
        writer = self.root / 'tools/write-zip.mjs'
        writer.write_text('await Bun.stdin.json(); console.log("partial"); process.exit(23);')
        failed = self.tool('package.py')
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('exit status 23', failed.stderr)
        self.assertEqual(previous, {file.name: file.read_bytes() for file in self.output.iterdir()})

    def test_reproducible_zip_after_source_timestamp_changes(self):
        with patch.dict(os.environ, TZ='America/Los_Angeles'):
            first = self.tool('package.py')
        self.assertEqual(first.returncode, 0, first.stderr)
        path, = self.output.glob('*.zip')
        original = path.read_bytes()
        for file in self.sources:
            os.utime(self.root / file, (946684800, 946684800))
        with patch.dict(os.environ, TZ='Asia/Tokyo'):
            second = self.tool('package.py')
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(path.read_bytes(), original)
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                self.assertEqual(entry.date_time, (2026, 10, 8, 0, 0, 0))
                self.assertEqual((entry.external_attr >> 16) & 0o777, 0o644)

    def test_engines_package_round_trip(self):
        # Engines has no control.lua and keeps its notices in LICENSE.md.
        built = self.tool('package.py')
        self.assertEqual(built.returncode, 0, built.stderr)
        validated = self.tool('validate_package.py')
        self.assertEqual(validated.returncode, 0, validated.stderr)
        with zipfile.ZipFile(self.output / 'yi_engines_1.2.9.zip') as package:
            self.assertEqual(set(package.namelist()), {
                'yi_engines_1.2.9/' + name for name in self.sources
            })
            self.assertEqual(package.read('yi_engines_1.2.9/LICENSE.md'),
                             self.sources['LICENSE.md'].encode())

    def test_pending_notes_build_a_snapshot_without_editing_the_checkout(self):
        fragments = self.root / 'changelog/unreleased'
        fragments.mkdir(parents=True)
        (fragments / 'fix.txt').write_text('  Bugfixes:\n    - Fixed an issue.\n')
        (fragments / 'feature.txt').write_text('  Features:\n    - Added a feature.\n')
        self.git('add', 'changelog/unreleased')
        (fragments / 'untracked.txt').write_text('A local draft that should be ignored.')
        built = self.tool('package.py')
        self.assertEqual(built.returncode, 0, built.stderr)
        validated = self.tool('validate_package.py')
        self.assertEqual(validated.returncode, 0, validated.stderr)
        with zipfile.ZipFile(self.output / 'yi_engines_1.2.10.zip') as package:
            root = 'yi_engines_1.2.10/'
            self.assertEqual(json.loads(package.read(root + 'info.json'))['version'], '1.2.10')
            self.assertEqual(
                package.read(root + 'changelog.txt').decode(),
                '-' * 99 + '\nVersion: 1.2.10\n  Features:\n    - Added a feature.\n'
                '  Bugfixes:\n    - Fixed an issue.\n  Info:\n    - Development snapshot.\n'
                + self.sources['changelog.txt'],
            )
            self.assertFalse(any('/changelog/' in name for name in package.namelist()))
        for file in ('info.json', 'changelog.txt'):
            self.assertEqual((self.root / file).read_text(), self.sources[file])

    def test_snapshot_omits_info_date_and_keeps_the_published_section(self):
        fragment = self.root / 'changelog/unreleased/fix.txt'
        fragment.parent.mkdir(parents=True)
        fragment.write_text('  Bugfixes:\n    - Fixed an issue.\n')
        self.git('add', 'changelog/unreleased')
        built = self.tool('package.py')
        self.assertEqual(built.returncode, 0, built.stderr)
        with zipfile.ZipFile(self.output / 'yi_engines_1.2.10.zip') as package:
            packaged = json.loads(package.read('yi_engines_1.2.10/info.json'))
            text = package.read('yi_engines_1.2.10/changelog.txt').decode()
        self.assertNotIn('date', packaged)
        self.assertEqual(packaged['version'], '1.2.10')
        self.assertNotIn('Date:', text.split('Version: 1.2.9\n', 1)[0])
        self.assertIn('Date: 2026-12-06\n', text)
        self.assertEqual(json.loads((self.root / 'info.json').read_text())['date'], '2026-12-06')

    def test_stable_package_requires_matching_info_date(self):
        info = json.loads((self.root / 'info.json').read_text())
        del info['date']
        (self.root / 'info.json').write_text(json.dumps(info))
        missing = self.tool('package.py')
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn('date', missing.stderr)
        info = json.loads((self.root / 'info.json').read_text())
        info['date'] = '1999-01-01'
        (self.root / 'info.json').write_text(json.dumps(info))
        mismatch = self.tool('package.py')
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertIn('date', mismatch.stderr)
        info['date'] = '2026-12-06'
        (self.root / 'info.json').write_text(json.dumps(info))
        built = self.tool('package.py')
        self.assertEqual(built.returncode, 0, built.stderr)

    def test_crlf_changelog_packages_without_rewriting_history(self):
        crlf = self.sources['changelog.txt'].replace('\n', '\r\n').encode()
        (self.root / 'changelog.txt').write_bytes(crlf)
        built = self.tool('package.py')
        self.assertEqual(built.returncode, 0, built.stderr)
        with zipfile.ZipFile(self.output / 'yi_engines_1.2.9.zip') as package:
            self.assertEqual(package.read('yi_engines_1.2.9/changelog.txt'), crlf)
        self.assertEqual((self.root / 'changelog.txt').read_bytes(), crlf)

    def test_packaging_import_does_not_need_timezone_data(self):
        zone = self.workspace / 'empty-tz'
        zone.mkdir()
        env = os.environ.copy()
        env['PYTHONTZPATH'] = str(zone)
        result = subprocess.run(
            [sys.executable, '-B', '-c', 'import package'],
            cwd=ROOT / 'tools', env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('ZoneInfoNotFoundError', result.stderr)

    def test_invalid_fragment_fails_before_build(self):
        fragment = self.root / 'changelog/unreleased/fix.txt'
        fragment.parent.mkdir(parents=True)
        for content in ('Version: 1.2.10\n', '  Bugfixes:\n    - \n', '    - Missing category.\n'):
            with self.subTest(content=content):
                fragment.write_text(content)
                self.git('add', 'changelog/unreleased')
                built = self.tool('package.py')
                self.assertNotEqual(built.returncode, 0)
                self.assertIn('fix.txt:', built.stderr)
                self.assertEqual(list(self.output.iterdir()), [])

    def test_snapshot_version_carries_into_the_next_available_component(self):
        fragment = self.root / 'changelog/unreleased/fix.txt'
        fragment.parent.mkdir(parents=True)
        fragment.write_text('  Bugfixes:\n    - Fixed an issue.\n')
        self.git('add', 'changelog/unreleased')
        for published, snapshot in (('1.2.65535', '1.3.0'), ('1.65535.65535', '2.0.0')):
            with self.subTest(published=published):
                info = json.loads(self.sources['info.json'])
                (self.root / 'info.json').write_text(json.dumps({**info, 'version': published}))
                history = self.sources['changelog.txt'].replace('1.2.9', published)
                (self.root / 'changelog.txt').write_text(history)
                built = self.tool('package.py')
                self.assertEqual(built.returncode, 0, built.stderr)
                validated = self.tool('validate_package.py')
                self.assertEqual(validated.returncode, 0, validated.stderr)
                root = f'yi_engines_{snapshot}'
                with zipfile.ZipFile(self.output / f'{root}.zip') as package:
                    self.assertEqual(json.loads(package.read(f'{root}/info.json'))['version'], snapshot)
                    text = package.read(f'{root}/changelog.txt').decode()
                    self.assertIn(f'Version: {snapshot}\n  Bugfixes:\n    - Fixed an issue.\n', text)
                    self.assertTrue(text.endswith(history))
                self.assertEqual(json.loads((self.root / 'info.json').read_text())['version'], published)

    def test_duplicate_fragment_lines_fail_before_build(self):
        fragments = self.root / 'changelog/unreleased'
        fragments.mkdir(parents=True)
        for first, second in (
            ('    - Duplicate bullet.\n', '    - Duplicate bullet.\n'),
            ('    - Same entry.\n      Shared detail.\n',
             '    - Same entry.\n      Shared detail.\n'),
        ):
            with self.subTest(first=first, second=second):
                (fragments / 'first.txt').write_text('  Bugfixes:\n' + first)
                (fragments / 'second.txt').write_text('  Bugfixes:\n' + second)
                self.git('add', 'changelog/unreleased')
                built = self.tool('package.py')
                self.assertNotEqual(built.returncode, 0)
                self.assertIn('Duplicate changelog line in Bugfixes', built.stderr)
                self.assertIn('first.txt', built.stderr)
                self.assertIn('second.txt', built.stderr)
                self.assertEqual(list(self.output.iterdir()), [])

    def test_shared_continuation_and_placeholders_are_not_duplicate_notes(self):
        fragments = self.root / 'changelog/unreleased'
        fragments.mkdir(parents=True)
        shared = '      in the same building.\n'
        (fragments / 'first.txt').write_text('  Bugfixes:\n    - First entry.\n' + shared)
        (fragments / 'second.txt').write_text('  Bugfixes:\n    - Second entry.\n' + shared)
        (fragments / 'README.md').write_text('not a player note\n')
        (fragments / '.gitkeep').write_text('\n')
        self.git('add', 'changelog/unreleased')
        built = self.tool('package.py')
        self.assertEqual(built.returncode, 0, built.stderr)
        with zipfile.ZipFile(self.output / 'yi_engines_1.2.10.zip') as package:
            text = package.read('yi_engines_1.2.10/changelog.txt').decode()
        self.assertEqual(text.count(shared), 2)
        self.assertIn('    - First entry.\n', text)
        self.assertIn('    - Second entry.\n', text)
        self.assertNotIn('not a player note', text)

    def test_placeholder_files_do_not_make_a_snapshot(self):
        notes = self.root / 'changelog/unreleased'
        notes.mkdir(parents=True)
        (notes / 'README.md').write_text('not a player note\n')
        (notes / '.gitkeep').write_text('\n')
        self.git('add', 'changelog/unreleased')
        built = self.tool('package.py')
        self.assertEqual(built.returncode, 0, built.stderr)
        self.assertTrue((self.output / 'yi_engines_1.2.9.zip').exists())
        self.assertFalse((self.output / 'yi_engines_1.2.10.zip').exists())

    def test_tracked_symlink_cannot_ship_runner_file(self):
        outside = self.workspace / 'runner-file'
        outside.write_text('run-owned external sentinel\n')
        file = 'runner-file.txt'
        (self.root / file).symlink_to(outside)
        self.sources[file] = ''
        self.git('add', '--', file)
        self.assert_source_rejected(file)

    def test_metadata_symlink_is_rejected_before_reading(self):
        outside = self.workspace / 'runner-info.json'
        outside.write_text(self.sources['info.json'])
        (self.root / 'info.json').unlink()
        (self.root / 'info.json').symlink_to(outside)
        self.git('add', '--', 'info.json')
        self.assert_source_rejected('info.json')

    def test_source_under_external_directory_symlink_is_rejected(self):
        directory = self.root / 'graphics'
        directory.mkdir()
        file = 'graphics/fixture.png'
        (self.root / file).write_text('fixture art\n')
        self.sources[file] = ''
        self.git('add', '--', file)
        outside = self.workspace / 'runner-directory'
        directory.rename(outside)
        directory.symlink_to(outside, target_is_directory=True)
        self.assert_source_rejected(file)

    def test_windows_traversal_filename_is_rejected(self):
        file = r'safe\..\..\outside.lua'
        (self.root / file).write_text('return true\n')
        self.sources[file] = ''
        self.git('add', '--', file)
        self.assert_source_rejected(file)

    def test_unsafe_metadata_cannot_overwrite_outside_output(self):
        cases = (
            ('name', '../escaped', 'escaped_1.2.9.zip'),
            ('version', '1/../../escaped', 'escaped.zip'),
        )
        # Make the version-derived intermediate directory exist so the old
        # builder actually reaches the escaping file, rather than a setup error.
        (self.output / 'yi_engines_1').mkdir()
        for key, value, escaped_name in cases:
            with self.subTest(field=key):
                info = json.loads(self.sources['info.json'])
                info[key] = value
                (self.root / 'info.json').write_text(json.dumps(info))
                escaped = self.workspace / escaped_name
                sentinel = b'preserve preexisting outside file\n'
                escaped.write_bytes(sentinel)
                (self.output / 'SHA256SUMS').write_text('preserve existing checksum\n')
                (self.output / 'yi_engines_1.2.9.zip').write_bytes(b'preserve existing package\n')
                existing = {
                    path.relative_to(self.output): path.read_bytes()
                    for path in self.output.rglob('*') if path.is_file()
                }
                result = self.tool('package.py')
                validation = self.tool('validate_package.py')
                self.assertNotEqual(validation.returncode, 0, validation.stdout)
                self.assertIn(f'info.json: invalid {key}', validation.stderr)
                self.assertTrue(escaped.read_bytes() == sentinel, 'Preexisting outside file was overwritten')
                self.assertEqual({
                    path.relative_to(self.output): path.read_bytes()
                    for path in self.output.rglob('*') if path.is_file()
                }, existing)
                self.assertNotEqual(result.returncode, 0, result.stdout)


if __name__ == '__main__':
    unittest.main()
