"""Every inline bctr table in the retail image vs the cases the generated code recovered.

python -I tools/switch_completeness.py <generated dir> <.text segment dump>
  generated dir: the codegen output (e.g. port/generated/default)
  .text dump:    the retail image's .text section as raw bytes, loaded at 0x846F0000 (e.g. exported from Ghidra)

Same site idiom as ghidra/ExportInlineSwitches.java (lis/addi r12, rlwinm, lwzx, mtctr, bctr, table at bctr+4), but
that exporter drops a table when code sits between its last word and its first case body (cursor != firstCase), which
is exactly the 84C67838 shape. Here the table length is taken three ways:
  strict = Ghidra's rule (only when the table ends at its first case body)
  loose  = consecutive words that are aligned targets inside .text, stopping at the first forward case body
  bound  = N+1 from the nearest `cmplwi rSel,N` followed by bgt on that field, in the 12 instructions before the site, when present
A switch is SHORT when the generated case count is below loose (or bound). Overrides in inline_switches.toml are
reported as covered. Read-only.
"""
import os
import re
import struct
import sys
import tomllib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0, str(root / 'tools'))
from audit_inline_switches import read_emitted  # upstream's parser of generated dispatches

if len(sys.argv) < 3:
    sys.exit(__doc__)
gen = Path(sys.argv[1]).resolve()
text_base = 0x846F0000
text = Path(sys.argv[2]).resolve().read_bytes()
text_end = text_base + len(text)
word = lambda va: struct.unpack_from('>I', text, va - text_base)[0]
known = {t['address']: len(t['labels']) for t in
         tomllib.load(open('port/config/inline_switches.toml', 'rb'))['switch_tables']}

emitted = {}
for f in gen.glob('*_recomp.*.cpp'):
    emitted.update(read_emitted(f.read_text(encoding='utf-8')))

rows, unmatched = [], []
for site in range(text_base + 20, text_end - 4, 4):
    if word(site) != 0x4E800420:
        continue
    lis, addi, scale = word(site - 20), word(site - 16), word(site - 12)
    if ((lis & 0xFFFF0000) != 0x3D800000 or (addi & 0xFFFF0000) != 0x398C0000 or (scale & ~0x03E00000) != 0x5400103A
            or word(site - 8) != 0x7C0C002E or word(site - 4) != 0x7C0903A6):
        continue
    table = (((lis & 0xFFFF) << 16) + struct.unpack('>h', struct.pack('>H', addi & 0xFFFF))[0]) & 0xFFFFFFFF
    if table != site + 4:
        continue
    sel = (scale >> 21) & 31
    labels, cur, first = [], table, text_end
    while cur < first and cur + 4 <= text_end:
        t = word(cur)
        if t < text_base or t >= text_end or t & 3:
            break
        labels.append(t)
        if t > table:  # backward targets (loop heads, earlier blocks) do not bound the array
            first = min(first, t)
        cur += 4
    strict = len(labels) if cur == first else None
    bound = None
    for back in range(site - 24, site - 72, -4):  # cmplwi crX,rSel,N = 0x2800xxxx | sel<<16 (crf in bits 6-8)
        w = word(back)
        if (w >> 26) == 10 and ((w >> 16) & 31) == sel and not (w >> 21) & 1:
            crf = (w >> 23) & 7  # must be followed by bgt on that field (bc BO=12, BI=crf*4+1) within 3 words
            bgt = lambda x: x >> 26 == 16 and (x >> 21) & 0x1C == 0x0C and (x >> 16) & 31 == crf * 4 + 1  # BO 12/13/15
            if any(bgt(word(back + k)) for k in (4, 8, 12)):
                bound = (w & 0xFFFF) + 1
                break
    e = emitted.get(table)
    if e is None:
        unmatched.append((site, len(labels)))
        continue
    rows.append((site, e['function'], len(e['labels']), len(labels), strict, bound, known.get(site),
                 e['labels'] == labels[:len(e['labels'])]))

print(f'{len(rows) + len(unmatched)} image sites; {len(rows)} matched to generated dispatches; '
      f'{len(unmatched)} unmatched; {len(known)} toml overrides')
print(f'bounded by cmplwi+bgt: {sum(r[5] is not None for r in rows)}; '
      f'Ghidra strict rule accepts: {sum(r[4] is not None for r in rows)} (the rest have code between table and cases)')
short = [r for r in rows if r[2] < max(r[3], r[5] or 0)]
print(f'\nSHORT (generated < image), {len(short)}:')
print('  site      function       gen  loose strict bound  toml  prefix-agrees')
for s, fn, g, lo, st, b, k, ok in short:
    print(f'  {s:08X}  {fn:<13} {g:>4} {lo:>6} {str(st):>6} {str(b):>5} {str(k):>5}  {ok}')
bad = [r for r in rows if not r[7]]
print(f'\ngenerated targets differ from the image table, {len(bad)}:')
for s, fn, g, lo, st, b, k, ok in bad:
    print(f'  {s:08X}  {fn:<13} gen {g} loose {lo}')
odd = [r for r in rows if r[5] and r[5] != r[3]]
print(f'\nbound disagrees with loose length (inspect), {len(odd)}:')
for s, fn, g, lo, st, b, k, ok in odd:
    print(f'  {s:08X}  {fn:<13} gen {g} loose {lo} bound {b}')
print(f'\nunmatched sites (no generated dispatch parsed), {len(unmatched)}:')
for s, n in unmatched[:40]:
    print(f'  {s:08X}  loose {n}')
