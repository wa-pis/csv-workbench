#!/usr/bin/env python3
"""Static inspection of actual archives. Never launch or import bundled code.

Use repository Python 3.12: inspect_packages.py --output NEW.json ARCHIVE...
Creates a fresh retained extraction directory; never deletes existing files.
"""
import argparse
import dis
import hashlib
import importlib.util
import inspect
import json
import marshal
import os
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import types
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

import PyInstaller
from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def descriptor(path):
    path = Path(path)
    return dict(path=str(path.resolve()), bytes=path.stat().st_size,
                sha256=digest(path))


def checked(command):
    result = subprocess.run(command, capture_output=True, text=True,
                            timeout=120, check=False)
    record = dict(command=command, returncode=result.returncode,
                  stdout=result.stdout, stderr=result.stderr)
    if result.returncode:
        raise RuntimeError(json.dumps(record))
    return record


def safe_name(name):
    if not name or '\0' in name or '\\' in name:
        raise ValueError(f'Unsafe member: {name!r}')
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or ':' in path.parts[0]:
        raise ValueError(f'Unsafe path: {name!r}')
    return path.as_posix().rstrip('/')


def normalized(parts):
    out = []
    for part in parts:
        if part in ('', '.'):
            continue
        if part == '..':
            if not out:
                raise ValueError('Link escapes extraction root')
            out.pop()
        else:
            out.append(part)
    return out


def validate_members(members):
    links, seen = {}, set()
    for name, kind, target in members:
        safe_name(name)
        if name in seen:
            raise ValueError(f'Duplicate member: {name!r}')
        seen.add(name)
        if kind == 'symlink':
            if (not target or '\0' in target or '\\' in target
                    or PurePosixPath(target).is_absolute()
                    or ':' in PurePosixPath(target).parts[0]):
                raise ValueError(f'Unsafe link: {name!r}')
            links[name] = target
        elif kind == 'hardlink':
            safe_name(target)
        elif kind not in ('file', 'directory'):
            raise ValueError(f'Unsupported member: {kind}')
    for name, _, _ in members:
        pending = normalized(PurePosixPath(name).parts)
        for _ in range(len(links) + 1):
            for index in range(1, len(pending) + 1):
                prefix = '/'.join(pending[:index])
                if prefix in links:
                    pending = normalized([*pending[:index - 1],
                        *PurePosixPath(links[prefix]).parts, *pending[index:]])
                    break
            else:
                break
        else:
            raise ValueError(f'Symlink cycle: {name!r}')


def extract_archive(archive, destination):
    destination.mkdir()
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as source:
            members = []
            for info in source.infolist():
                mode = info.external_attr >> 16
                kind = ('directory' if info.is_dir() else
                        'symlink' if stat.S_ISLNK(mode) else 'file')
                target = source.read(info).decode('utf-8') if kind == 'symlink' else None
                members.append((safe_name(info.filename), kind, target))
            validate_members(members)
        if sys.platform != 'darwin':
            raise RuntimeError('ZIP extraction requires macOS ditto for bundle metadata')
        method = checked(['ditto', '-x', '-k', str(archive), str(destination)])
    else:
        with tarfile.open(archive, 'r:*') as source:
            entries = source.getmembers()
            members = [(safe_name(x.name), 'file' if x.isfile() else
                'directory' if x.isdir() else 'symlink' if x.issym() else
                'hardlink' if x.islnk() else 'other', x.linkname) for x in entries]
            validate_members(members)
            for item, (name, kind, _) in zip(entries, members, strict=True):
                path = destination / name
                if kind == 'directory':
                    path.mkdir(parents=True, exist_ok=True)
                elif kind == 'file':
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with source.extractfile(item) as incoming, path.open('xb') as outgoing:
                        shutil.copyfileobj(incoming, outgoing)
                    path.chmod(stat.S_IMODE(item.mode))
            for item, (name, kind, target) in zip(entries, members, strict=True):
                path = destination / name
                if kind in ('symlink', 'hardlink'):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if kind == 'symlink':
                        path.symlink_to(target)
                    else:
                        os.link(destination / safe_name(target), path)
            for item, (name, kind, _) in reversed(list(zip(entries, members, strict=True))):
                if kind == 'directory':
                    (destination / name).chmod(stat.S_IMODE(item.mode))
        method = 'validated tarfile files/directories/links, original modes preserved'
    root = destination.resolve()
    if any(not p.resolve().is_relative_to(root) for p in destination.rglob('*')):
        raise ValueError('Extracted member escapes root')
    return dict(members=len(members), method=method,
                directory=str(root), retained=True)


def executable_header(path):
    size = path.stat().st_size
    with path.open('rb') as stream:
        head = stream.read(64)
        if head[:2] == b'MZ':
            offset = struct.unpack_from('<I', head, 60)[0]
            if offset > size - 26:
                raise ValueError('PE header outside executable')
            stream.seek(offset)
            pe = stream.read(26)
            machine = struct.unpack_from('<H', pe, 4)[0]
            optional = struct.unpack_from('<H', pe, 24)[0]
            if pe[:4] != b'PE\0\0' or (machine, optional) != (0x8664, 0x20B):
                raise ValueError('Expected PE32+ AMD64')
            return dict(format='PE32+', architectures=['x86_64'],
                        machine=machine, optional_header_magic=optional)
        if head[:4] == b'\x7fELF':
            machine = struct.unpack_from('<H', head, 18)[0]
            if head[4] != 2 or head[5] != 1 or machine != 62:
                raise ValueError('Expected little-endian ELF64 x86_64')
            return dict(format='ELF64', architectures=['x86_64'], machine=machine)
        if head[:4] in (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf'):
            endian = '<' if head[:4] == b'\xcf\xfa\xed\xfe' else '>'
            cpu = struct.unpack_from(endian + 'I', head, 4)[0]
            arch = {0x01000007: 'x86_64', 0x0100000C: 'arm64'}.get(cpu)
            if arch is None:
                raise ValueError(f'Unsupported Mach-O CPU: {cpu}')
            return dict(format='Mach-O64', architectures=[arch], cpu_type=cpu)
        if head[:4] in (b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca',
                        b'\xca\xfe\xba\xbf', b'\xbf\xba\xfe\xca'):
            raise ValueError('Fat Mach-O detected; separate-architecture packages required')
        raise ValueError(f'Unsupported executable header: {head[:4].hex()}')


def static_assignments(code, attribute):
    """Read module-top literal assignments; never evaluate any instruction."""
    result, previous = {}, None
    for instruction in dis.get_instructions(code):
        if (instruction.opname in ('STORE_NAME', 'STORE_GLOBAL') and previous is not None
                and previous.opname == 'LOAD_CONST'
                and instruction.argval == attribute
                and isinstance(previous.argval, str)):
            name = instruction.argval
            if name in result:
                raise ValueError(f'Multiple static version assignments: {name}')
            result[name] = previous.argval
        previous = instruction
    return result


def pyinstaller_versions(executable, expected):
    archive = CArchiveReader(str(executable))
    size = executable.stat().st_size
    if not 0 <= archive._start_offset < archive._end_offset <= size:
        raise ValueError('CArchive outside executable')
    names = [name for name, entry in archive.toc.items() if entry[-1] == 'z']
    if len(names) != 1:
        raise ValueError(f'Expected one embedded PYZ: {names!r}')
    pyz = archive.open_embedded_archive(names[0])
    with executable.open('rb') as stream:
        stream.seek(pyz._start_offset)
        header = stream.read(12)
    if header[:4] != b'PYZ\0' or header[4:8] != importlib.util.MAGIC_NUMBER:
        raise ValueError('PYZ bytecode magic differs from inspector; use matching Python')
    modules = {}
    requested = {'csv_workbench': '__version__', 'PySide6': '__version__',
                 'shiboken6': '__version__', 'polars._plr': 'PKG_VERSION',
                 'duckdb': '__version__', 're2': '__version__',
                 'charset_normalizer': '__version__'}
    for name, attribute in requested.items():
        if name not in pyz.toc:
            modules[name] = dict(status='module not present in embedded PYZ')
            continue
        kind, offset, length = pyz.toc[name]
        if kind not in (0, 1) or not 0 <= offset < size or not 0 < length <= 16 * 1024 * 1024:
            raise ValueError(f'Invalid PYZ version module entry: {name}')
        raw = pyz.extract(name, raw=True)
        if len(raw) > 64 * 1024 * 1024:
            raise ValueError('Version module unexpectedly large')
        code = marshal.loads(raw)
        if not isinstance(code, types.CodeType):
            raise ValueError(f'PYZ entry is not code: {name}')
        assignments = static_assignments(code, attribute)
        version = assignments.get(attribute)
        modules[name] = dict(status='literal found' if version else
            'code present; no direct static version assignment', attribute=attribute,
            version=version, marshaled_code_bytes=len(raw),
            marshaled_code_sha256=hashlib.sha256(raw).hexdigest(),
            code_filename=code.co_filename)
    if modules['csv_workbench'].get('version') != expected:
        raise ValueError('Embedded csv_workbench.__version__ mismatch')
    if not modules['PySide6'].get('version') or not modules['shiboken6'].get('version'):
        raise ValueError('Missing literal bundled PySide6/shiboken6 version')
    return dict(carchive_entry_count=len(archive.toc), pyz_entry=names[0],
        pyz_module_count=len(pyz.toc), pyz_header_hex=header.hex(),
        python_magic_equal=True, modules=modules,
        method='CArchive/PYZ raw extraction, marshal.loads and module-top dis literal assignment; bundled code never imported/evaluated/executed')


def inspect_package(archive, destination, expected):
    original = descriptor(archive)
    extraction = extract_archive(archive, destination)
    bundles = [p for p in destination.rglob('*.app') if p.is_dir()
               and '__MACOSX' not in p.parts]
    mac = None
    if bundles:
        if len(bundles) != 1:
            raise ValueError('Expected one application bundle')
        bundle = bundles[0]
        plist = bundle / 'Contents/Info.plist'
        info = plistlib.loads(plist.read_bytes())
        versions = {key: info.get(key) for key in
                    ('CFBundleShortVersionString', 'CFBundleVersion')}
        if set(versions.values()) != {expected}:
            raise ValueError(f'Bundle versions mismatch: {versions}')
        executable = bundle / 'Contents/MacOS' / info['CFBundleExecutable']
        mac = dict(bundle=str(bundle.resolve()), plist=descriptor(plist),
                   versions=versions,
                   signature=checked(['codesign', '--verify', '--deep', '--strict',
                                      str(bundle.resolve())]))
    else:
        candidates = [p for p in destination.rglob('*') if p.is_file()
                      and p.name in ('csv-workbench', 'csv-workbench.exe')]
        if len(candidates) != 1:
            raise ValueError(f'Expected one main executable: {candidates}')
        executable = candidates[0]
    header = executable_header(executable)
    if bool(mac) != (header['format'] == 'Mach-O64'):
        raise ValueError('Bundle/executable platform mismatch')
    label = archive.name.lower()
    expected_header = ('PE32+' if 'windows' in label else 'ELF64' if 'linux' in label
                       else 'Mach-O64' if 'macos' in label or 'darwin' in label else None)
    expected_arch = 'arm64' if 'arm64' in label else 'x86_64'
    if expected_header and (header['format'], header['architectures']) != (expected_header, [expected_arch]):
        raise ValueError('Actual executable header differs from named platform/architecture')
    embedded = pyinstaller_versions(executable, expected)
    metadata = []
    for path in sorted(destination.rglob('*.dist-info/METADATA')):
        info = BytesParser().parsebytes(path.read_bytes(), headersonly=True)
        metadata.append(dict(name=info.get('Name'), version=info.get('Version'),
                             file=descriptor(path)))
    dependencies = {
        name: dict(version=entry.get('version'), evidence='PYZ module literal',
                   status=entry['status'])
        for name, entry in embedded['modules'].items() if name != 'csv_workbench'
    }
    for item in metadata:
        dependencies['distribution:' + str(item['name'])] = dict(
            version=item['version'], evidence='bundled dist-info/METADATA',
            sha256=item['file']['sha256'])
    final = descriptor(archive)
    if original != final:
        raise ValueError('Input archive changed during inspection')
    return dict(archive=original, archive_after=final, archive_unchanged=True,
        extraction=extraction, executable=descriptor(executable), header=header,
        executable_mode=oct(stat.S_IMODE(executable.stat().st_mode)),
        embedded_python=embedded, bundled_distribution_metadata=metadata,
        dependency_versions=dependencies, macos=mac, accepted=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expected-version', default='0.4.0')
    parser.add_argument('--partial', action='store_true',
                        help='Inspect subset without admitting the complete matrix')
    parser.add_argument('archives', type=Path, nargs='+')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists; choose a new evidence path')
    archives = [p.resolve(strict=True) for p in args.archives]
    if len(set(archives)) != len(archives):
        parser.error('Duplicate archive input')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='static-package-inspection-',
                                     dir=args.output.parent.resolve()))
    helper_before = descriptor(__file__)
    provenance = dict(python=sys.version, executable=sys.executable,
        python_magic_hex=importlib.util.MAGIC_NUMBER.hex(),
        pyinstaller_version=PyInstaller.__version__,
        carchive_reader=descriptor(inspect.getfile(CArchiveReader)),
        pyz_reader=descriptor(inspect.getfile(ZlibArchiveReader)),
        helper_before=helper_before,
        APIs=['CArchiveReader.toc/open_embedded_archive',
              'ZlibArchiveReader.toc/extract(raw=True)', 'marshal.loads',
              'dis.get_instructions(module code only)'])
    result = dict(schema_version=1, expected_version=args.expected_version,
        inspection_root=str(directory), provenance=provenance, packages=[],
        scope='Static archive/header/PYZ/plist/signature inspection only; no bundled code launched/imported/evaluated/executed.',
        limitations=['Signature integrity is not Developer ID, notarization, Gatekeeper or native launch acceptance.',
            'Dependency literals/distribution metadata establish Python package versions; native DuckDB/Polars engine versions are not independently proved.',
            'Missing dependency version metadata is unavailable, never inferred from filenames or arbitrary strings.',
            'Extracted evidence is retained; this helper deletes no files.'])
    for index, archive in enumerate(archives):
        try:
            entry = inspect_package(archive, directory / f'package-{index + 1}',
                                    args.expected_version)
        except Exception as error:
            entry = dict(archive=descriptor(archive), accepted=False,
                         error_type=type(error).__name__, error=str(error))
        result['packages'].append(entry)
    observed = [(p['header']['format'], p['header']['architectures'][0])
                for p in result['packages'] if p['accepted']]
    expected = [('PE32+', 'x86_64'), ('ELF64', 'x86_64'),
                ('Mach-O64', 'arm64'), ('Mach-O64', 'x86_64')]
    result['complete_matrix_required'] = not args.partial
    result['complete_matrix_accepted'] = sorted(observed) == sorted(expected)
    result['accepted'] = (all(p['accepted'] for p in result['packages'])
                          and (args.partial or result['complete_matrix_accepted']))
    provenance['helper_after'] = descriptor(__file__)
    result['helper_unchanged'] = helper_before == provenance['helper_after']
    result['accepted'] = result['accepted'] and result['helper_unchanged']
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(dict(output=str(args.output), accepted=result['accepted'],
                          packages=len(result['packages']))))
    return 0 if result['accepted'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
