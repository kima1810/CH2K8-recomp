"""crash_where.py - symbolize a ch2k8.exe crash dump.

Prints the exception record, the faulting address as module+offset, and the nearest preceding symbol from the
linker map (recompiled guest functions are named sub_XXXXXXXX). Then scans the faulting thread's stack for values
inside ch2k8.exe and symbolizes each as a return-address candidate. Read-only: it never writes anything.

Needs Python 3 and the minidump package:  pip install minidump

Run:  python crash_where.py <dump.dmp> <ch2k8.exe.map> [stack words to scan, default 512]

The map must come from the same build as the dump (the .map file the linker writes next to ch2k8.exe).
"""
import bisect
import re
import struct
import sys

try:
    from minidump.minidumpfile import MinidumpFile
except ImportError:
    sys.exit('needs the minidump package: pip install minidump')

if len(sys.argv) < 3:
    sys.exit(__doc__)
dump, mapfile = sys.argv[1], sys.argv[2]
words = int(sys.argv[3]) if len(sys.argv) > 3 else 512

# lld /MAP: lines "  Address  Size  Align Out In Symbol"; MSVC link: " 0001:00000000  name  0000000140001000 f obj"
syms = []
for line in open(mapfile, encoding='utf-8', errors='replace'):
    m = re.match(r'\s*([0-9a-fA-F]{8,16})\s+[0-9a-fA-F]+\s+\d+\s+(\S+)\s*$', line)
    if m:
        syms.append((int(m.group(1), 16), m.group(2)))
        continue
    m = re.match(r'\s*[0-9a-fA-F]{4}:[0-9a-fA-F]{8}\s+(\S+)\s+([0-9a-fA-F]{16})\s', line)
    if m:
        syms.append((int(m.group(2), 16), m.group(1)))
syms.sort()
addrs = [a for a, _ in syms]


def sym(va):
    i = bisect.bisect_right(addrs, va) - 1
    return f'{syms[i][1]}+0x{va - syms[i][0]:X}' if i >= 0 else '?'


md = MinidumpFile.parse(dump)
mods = [(m.baseaddress, m.baseaddress + m.size, m.name.split('\\')[-1]) for m in md.modules.modules]
exe = next(m for m in mods if m[2].lower() == 'ch2k8.exe')
pref = 0x140000000  # map addresses assume the preferred image base


def where(va):
    for lo, hi, name in mods:
        if lo <= va < hi:
            return name, va - lo
    return None, None


exc = md.exception.exception_records[0]
rec = exc.ExceptionRecord
print(f'exception 0x{rec.ExceptionCode_raw:08X} at 0x{rec.ExceptionAddress:X} thread {exc.ThreadId} '
      f'params {[hex(p) for p in rec.ExceptionInformation[:rec.NumberParameters]]}')
name, off = where(rec.ExceptionAddress)
print(f'  in {name}+0x{off:X}' + (f'  ->  {sym(pref + off)}' if name and name.lower() == 'ch2k8.exe' else ''))

ctx = None
for t in md.threads.threads:
    if t.ThreadId == exc.ThreadId:
        reader = md.get_reader()
        ctx = t.ContextObject
        rsp = ctx.Rsp
        print(f'  RIP 0x{ctx.Rip:X} RSP 0x{rsp:X}')
        try:
            raw = reader.read(rsp, words * 8)
        except Exception as e:  # stack not fully captured
            raw = b''
            print('  stack read failed:', e)
        seen = 0
        for i in range(0, len(raw) - 7, 8):
            v = struct.unpack_from('<Q', raw, i)[0]
            if exe[0] <= v < exe[1]:
                print(f'  [rsp+0x{i:X}] {sym(pref + v - exe[0])}')
                seen += 1
                if seen >= 25:
                    break
        break
