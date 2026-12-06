#!/usr/bin/env python3
"""Validate mod metadata and the distributable ZIP without loading Factorio."""
import argparse
import hashlib
from pathlib import Path
import re
import zipfile

from package import ROOT, package_inputs, release_source


def validate(output):
    info, sources, overrides = package_inputs()
    for key in ('name', 'version', 'title', 'author', 'factorio_version'):
        if not isinstance(info.get(key), str) or not info[key].strip():
            raise ValueError(f'info.json: {key} must be a nonempty string')
    if not re.fullmatch(r'\d+\.\d+', info['factorio_version']):
        raise ValueError(f'info.json: invalid factorio_version: {info["factorio_version"]!r}')
    dependencies = info.get('dependencies')
    if not isinstance(dependencies, list) or not dependencies or not all(
        isinstance(value, str) and value.strip() for value in dependencies
    ):
        raise ValueError('info.json: dependencies must be a nonempty list of strings')

    name = f'{info["name"]}_{info["version"]}'
    archive = output / f'{name}.zip'
    expected = set(sources)
    required = {
        'info.json', 'data.lua', 'data-updates.lua', 'data-final-fixes.lua',
        'settings.lua', 'LICENSE.md', 'changelog.txt'
    }
    if not required <= expected:
        raise ValueError(f'Missing required release sources: {sorted(required - expected)}')
    for file in expected:
        release_source(file)
    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
        if len(names) != len(set(names)) or set(names) != {f'{name}/{file}' for file in expected}:
            raise ValueError('ZIP entries differ from the expected tracked release files')
        if package.testzip() is not None:
            raise ValueError('ZIP failed its CRC check')
        for file in expected:
            content = overrides[file] if file in overrides else release_source(file).read_bytes()
            if package.read(f'{name}/{file}') != content:
                raise ValueError(f'ZIP content differs from source: {file}')
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    if (output / 'SHA256SUMS').read_text() != f'{checksum}  {archive.name}\n':
        raise ValueError('SHA256SUMS does not match the mod ZIP')
    print(f'PASS metadata, {len(expected)} packaged files, notices and checksum')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/dist')
    validate(parser.parse_args().output)
