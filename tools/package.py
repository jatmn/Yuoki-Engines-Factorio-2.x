#!/usr/bin/env python3
"""Build a deterministic Yuoki Engines mod ZIP from tracked release sources."""
import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import stat
import zipfile

from changelog import (
    collect, fragment_files, next_snapshot_version, section, tracked_files, validate_latest_section,
    version_parts,
)
from release_metadata import require_stable_dates

ROOT = Path(__file__).resolve().parents[1]


def release_source(file):
    if '\\' in file or PureWindowsPath(file).drive or any(
        part in {'', '.', '..'} for part in file.split('/')
    ):
        raise ValueError(f'Unsafe release path: {file!r}')
    source = ROOT / file
    if not stat.S_ISREG(source.lstat().st_mode) or not source.resolve().is_relative_to(ROOT):
        raise ValueError(f'Release source must be a regular file within the checkout: {file!r}')
    return source


def package_inputs():
    info = json.loads(release_source('info.json').read_bytes())
    # Validate path-defining fields before any archive or checksum is written.
    for key, pattern in [('name', r'[A-Za-z0-9_-]+'), ('version', r'\d+\.\d+\.\d+')]:
        if not isinstance(info.get(key), str) or not re.fullmatch(pattern, info[key]):
            raise ValueError(f'info.json: invalid {key}: {info.get(key)!r}')
    parts = version_parts(info['version'])
    tracked = tracked_files(ROOT)
    overrides = {}
    # Validate the newest published section while keeping older text verbatim.
    history = release_source('changelog.txt').read_bytes().decode('utf-8')
    validate_latest_section(history, info['version'])
    notes = collect(fragment_files(ROOT, tracked), snapshot=True)
    if notes:
        # The snapshot section has no Date line, so it must not keep the previous release's day.
        info.pop('date', None)
        info['version'] = next_snapshot_version(parts)
        overrides = {
            'info.json': (json.dumps(info, indent=2, ensure_ascii=False) + '\n').encode('utf-8'),
            'changelog.txt': (section(info['version'], notes) + history).encode('utf-8'),
        }
    else:
        require_stable_dates(info, history)
    sources = []
    for file in tracked:
        relative = Path(file)
        if relative.parts[0] in {'tests', 'tools', 'docs', 'changelog', 'AGENTS.md', 'CONTRIBUTING.md'}:
            continue
        if any(part.startswith('.') or part in {'build', '__pycache__'} for part in relative.parts):
            continue
        sources.append(file)
    return info, sources, overrides


def pack(output):
    info, sources, overrides = package_inputs()
    name = f'{info["name"]}_{info["version"]}'
    target = output / f'{name}.zip'
    with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for file in sources:
            source = release_source(file)
            entry = zipfile.ZipInfo(f'{name}/{file}', date_time=(2026, 10, 8, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            package.writestr(entry, overrides[file] if file in overrides else source.read_bytes())
    (output / 'SHA256SUMS').write_text(
        f'{hashlib.sha256(target.read_bytes()).hexdigest()}  {target.name}\n'
    )
    print(target)
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/dist')
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    pack(output)
