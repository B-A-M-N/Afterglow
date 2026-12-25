#!/usr/bin/env python3
"""Read-only preflight for Afterglow's first provider-neutral distribution.

Use on an explicit scene, source file, .unitypackage or .zip. No extraction.
For local, trusted build outputs only. Never prints a matched value or URL.

0 = no listed markers, 1 = markers found, 2 = incomplete scan or input error.
"""
import io
import re
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

RULES = {
    'directory': r'fmhy[.]net|\bFMHY\b',
    'legacy-movies': r'vr-m[.]net|vr-m\\[.]net|VRMovie|Popcorn Palace',
    'legacy-browser': r'nya[.]llc|gay[.]arti[.]mediaui|Afterglow MediaUI',
    'external-search': r'yts[.]foulfoxhacks[.]dev|u2b[.]cx',
    'test-relay': r'free[.]nyst[.]live|AG_TEST_VIEW|roomTestFeed',
    'log-commands': r'AGRoom:|output_log_\*\.txt',
    'lab-preview': r'127[.]0[.]0[.]1:18975',
}
PATTERNS = {k: re.compile(v.encode('ascii'),re.I) for k,v in RULES.items()}
MAX_BYTES = 64 * 1024**2
MAX_TOTAL = 256 * 1024**2
MAX_FILES = 4096
DENY = {'.route','channel','.env','afterglow-lab.html','afterglow-agent.md',
        'movies.md','patch-mediaui.py','play-room.sh','test-build.sh'}

class Scan:
    def __init__(self):
        self.count = self.size = self.hits = 0
    def finding(self, where, rule, n=1):
        self.hits += 1
        print(f'{where}  {rule}  matches={n}')
    def visit(self, name, size, get_bytes, where, depth=0):
        self.count += 1
        self.size += size
        if depth>3 or size<0 or size>MAX_BYTES or self.size>MAX_TOTAL or self.count>MAX_FILES:
            raise ValueError('budget')
        p = PurePosixPath(name.replace(chr(92),'/').lower())
        if p.is_absolute() or '..' in p.parts or not p.name:
            raise ValueError('path')
        if p.suffix in {'.vrcw','.bundle','.unity3d'}:
            raise ValueError('opaque')
        if p.name in DENY or p.suffix in {'.log','.key','.pem','.pfx'} or any(
                k in p.parts for k in ('client-test','runs','__pycache__','.git','.venv')):
            self.finding(where,'excluded-file')
            return
        b = get_bytes()
        if len(b)!=size:
            raise ValueError('short read')
        if p.suffix=='.zip':
            with zipfile.ZipFile(io.BytesIO(b)) as z:
                seen = set()
                for i,m in enumerate(z.infolist(),1):
                    if m.is_dir():
                        continue
                    key = m.filename.lower()
                    if key in seen or m.external_attr>>28==10 or m.flag_bits & 1:
                        raise ValueError('zip entry')
                    seen.add(key)
                    self.visit(m.filename,m.file_size,lambda:z.read(m),f'{where}/zip#{i}',depth+1)
            if not seen:
                raise ValueError('empty zip')
            return
        if p.suffix=='.unitypackage':
            with tarfile.open(fileobj=io.BytesIO(b),mode='r:gz') as t:
                seen = set()
                for i,m in enumerate(t,1):
                    if m.isdir():
                        continue
                    if not m.isfile() or m.name in seen:
                        raise ValueError('tar entry')
                    seen.add(m.name)
                    self.visit(m.name,m.size,lambda:t.extractfile(m).read(),f'{where}/tar#{i}',depth+1)
            if not any(k.endswith('/asset') for k in seen):
                raise ValueError('missing assets')
            return
        if p.name=='pathname':
            target = PurePosixPath(b.decode('utf-8').strip().replace(chr(92),'/').lower())
            if target.name in DENY or 'client-test' in target.parts or target.suffix in {'.log','.key','.pem','.pfx'}:
                self.finding(where,'excluded-unity-path')
        plain = b.replace(bytes([0]),b'') if bytes([0]) in b else b
        for key, pattern in PATTERNS.items():
            n = sum(1 for _ in pattern.finditer(plain))
            if n:
                self.finding(where,key,n)
        # A protocol name is not a destination. A concrete push host is.
        for m in re.finditer(rb'rtmps?://([^\s"\'<>/]+)', plain):
            host = m.group(1).decode('ascii','replace').lower().split(':')[0]
            if host.endswith(('.invalid','.example','.test','.localhost')):
                continue
            if host in ('localhost','127.0.0.1','::1'):
                continue
            self.finding(where,'publisher-uri')

def main(paths):
    if not paths:
        print('Usage: python3 afterglow_release_check.py FILE [FILE ...]')
        return 2
    s = Scan()
    for i,value in enumerate(paths,1):
        try:
            p = Path(value)
            if p.is_symlink() or not p.is_file():
                raise ValueError('regular file required')
            s.visit(p.name,p.stat().st_size,p.read_bytes,f'input#{i}')
        except Exception as exc:
            print(f'input#{i}  INCOMPLETE ({type(exc).__name__}). Check type, limits and file integrity.')
            return 2
    print(f'files and containers={s.count}  findings={s.hits}')
    return int(bool(s.hits))

if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))