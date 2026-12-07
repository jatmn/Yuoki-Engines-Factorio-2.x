#!/usr/bin/env python3
"""Build the installable ZIP for a release tag.

Player notes and the release date are written by tools/release_metadata.py
before this command runs.
"""
import argparse
import json
from pathlib import Path

from changelog import fragment_files, tracked_files, version_parts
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
    parser.add_argument('--tag', required=True, help='Build a stable release and validate the ZIP')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/dist')
    args = parser.parse_args()
    prepare(args.tag, args.output)
