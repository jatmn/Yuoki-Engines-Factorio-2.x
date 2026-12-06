#!/usr/bin/env python3
"""Finalize Factorio notes or build the installable ZIP for a release tag."""
import argparse
from datetime import date
import json
from pathlib import Path

from changelog import (
    collect, fragment_files, prepared_date, section, tracked_files, validate_latest_section, version_parts,
)
from package import ROOT, pack, release_source
from validate_package import validate


def release_version(info):
    version = info['version']
    version_parts(version)
    manifest = json.loads(release_source('.github/.release-please-manifest.json').read_bytes())
    if not (version == manifest.get('.') == release_source('.github/version.txt').read_text().strip()):
        raise ValueError('info.json, Release Please manifest and version file must agree')
    if info['factorio_version'] != '2.1':
        raise ValueError('This release workflow targets Factorio 2.1')
    return version


def finalize(source, day, previous):
    metadata = release_source('info.json')
    info = json.loads(metadata.read_bytes())
    version = release_version(info)
    history = (source / 'changelog.txt').read_bytes().decode('utf-8')
    published = json.loads((source / 'info.json').read_bytes())['version']
    validate_latest_section(history, published)
    if version_parts(version) <= version_parts(published):
        raise ValueError('Release version must be newer than the published changelog')
    notes = collect(fragment_files(source, tracked_files(source)))
    pending = list(fragment_files(ROOT, tracked_files(ROOT)))
    changelog = release_source('changelog.txt')
    day = (prepared_date(changelog.read_text(encoding='utf-8'), version)
           or (previous and prepared_date(previous.read_text(encoding='utf-8'), version))
           or date.fromisoformat(day).isoformat())
    body = notes or '  Info:\n    - No player-facing changes.\n'
    changelog.write_bytes((section(version, body, day) + history).encode('utf-8'))
    if info.get('date') != day:
        info['date'] = day
        metadata.write_text(json.dumps(info, indent=4, ensure_ascii=False) + '\n', encoding='utf-8')
    for path in pending:
        path.unlink()


def prepare(tag, output):
    info = json.loads(release_source('info.json').read_bytes())
    if tag != f'v{release_version(info)}':
        raise ValueError('Release tag must match info.json, the manifest and the version file')
    if list(fragment_files(ROOT, tracked_files(ROOT))):
        raise ValueError('Finalize and remove player changelog fragments before building a release')
    output.mkdir(parents=True, exist_ok=True)
    archive = pack(output)
    validate(output)
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--tag', help='Build a stable release and validate the ZIP')
    mode.add_argument('--notes-from', type=Path, help='Finalize notes from a checked-out main commit')
    parser.add_argument('--date', default=date.today().isoformat(), help='UTC preparation date')
    parser.add_argument('--previous-changelog', type=Path, help='Previous release PR changelog')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/dist')
    args = parser.parse_args()
    if args.notes_from:
        finalize(args.notes_from.resolve(), args.date, args.previous_changelog)
    else:
        prepare(args.tag, args.output)
