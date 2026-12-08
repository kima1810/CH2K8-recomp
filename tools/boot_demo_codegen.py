"""Connect the benchmark matchup to the audited guest Demo_Menu callback."""

from pathlib import Path


INCLUDE = '#include "boot_demo_benchmark.h"\n'
PATCHES = {
    'sub_847626B0': (
        ('\t// ble cr6,0x84762794\n\tif (!ctx.cr6.gt) goto loc_84762794;',
         '\t// ble cr6,0x84762794\n'
         '\tif (!ctx.cr6.gt && !Ch2k8BootDemoEnabled()) goto loc_84762794;'),
    ),
    'sub_84762B20': (
        ('\tctx.lr = 0x84762DDC;\n\tsub_84D54A50(ctx, base);',
         '\tctx.lr = 0x84762DDC;\n\tif (Ch2k8BootDemoEnabled()) ctx.r4.u64 = 1;\n'
         '\tsub_84D54A50(ctx, base);'),
        ('\tctx.lr = 0x84762DE8;\n\tsub_84D54E08(ctx, base);',
         '\tctx.lr = 0x84762DE8;\n\tif (Ch2k8BootDemoEnabled()) ctx.r3.u64 = 1;\n'
         '\tsub_84D54E08(ctx, base);'),
        ('\tctx.cr6.compare<uint64_t>(ctx.r3.u64, ctx.r11.u64, ctx.xer);\n'
         '\t// blt cr6,0x847630e8\n\tif (ctx.cr6.lt) goto loc_847630E8;',
         '\tctx.cr6.compare<uint64_t>(ctx.r3.u64, ctx.r11.u64, ctx.xer);\n'
         '\t// blt cr6,0x847630e8\n'
         '\tif (ctx.cr6.lt && !Ch2k8BootDemoEnabled()) goto loc_847630E8;'),
    ),
    'sub_84BBA0D0': (
        ('\tREX_FUNC_PROLOGUE();\n\tPPCRegister temp{};\n\tuint32_t ea{};',
         '\tREX_FUNC_PROLOGUE();\n\tif (Ch2k8HoldBootDemoTipoff(base)) return;\n'
         '\tconst Ch2k8BootDemoTick benchmark_tick(ctx, base);\n'
         '\tPPCRegister temp{};\n\tuint32_t ea{};'),
    ),
    'sub_84D548F0': (
        ('\tREX_FUNC_PROLOGUE();\n\t// mr r11,r3',
         '\tREX_FUNC_PROLOGUE();\n'
         '\tif (ctx.r3.u32 == 0x8576DFA8 && Ch2k8BootDemoRandom(ctx, base, false)) return;\n'
         '\t// mr r11,r3'),
    ),
    'sub_84D54950': (
        ('\tREX_FUNC_PROLOGUE();\n\tPPCRegister temp{};\n\t// lis r10,-32256',
         '\tREX_FUNC_PROLOGUE();\n'
         '\tif (ctx.r3.u32 == 0x8576DFA8 && Ch2k8BootDemoRandom(ctx, base, true)) return;\n'
         '\tPPCRegister temp{};\n\t// lis r10,-32256'),
    ),
    'sub_84722638': (
        ('\tctx.lr = 0x84722B5C;\n\tsub_84D24010(ctx, base);',
         '\tctx.lr = 0x84722B5C;\n\tCh2k8SetBootDemoCamera(ctx, base);\n'
         '\tsub_84D24010(ctx, base);'),
    ),
    'sub_84B88258': (
        ('\t// bgt cr6,0x84b882a4\n\tif (ctx.cr6.gt) goto loc_84B882A4;',
         '\t// bgt cr6,0x84b882a4\n'
         '\tif (ctx.cr6.gt || Ch2k8BootDemoActive(base)) goto loc_84B882A4;'),
    ),
    'sub_847C5A08': (
        ('\t// bgt cr6,0x847c5b64\n\tif (ctx.cr6.gt) goto loc_847C5B64;',
         '\t// bgt cr6,0x847c5b64\n'
         '\tif (ctx.cr6.gt && !Ch2k8BootDemoEnabled()) goto loc_847C5B64;'),
        ('\t// bge cr6,0x847c5b64\n\tif (!ctx.cr6.lt) goto loc_847C5B64;',
         '\t// bge cr6,0x847c5b64\n'
         '\tif (!ctx.cr6.lt && !Ch2k8BootDemoEnabled()) goto loc_847C5B64;'),
    ),
    'sub_8472C610': (
        ('\tctx.lr = 0x8472C678;\n\tsub_84BFDBD0(ctx, base);',
         '\tctx.lr = 0x8472C678;\n\tCh2k8RunBootDemoSelector(ctx, base);'),
    ),
    'sub_84BFDBD0': (
        ('\tctx.lr = 0x84BFDC04;\n\tsub_84848548(ctx, base);',
         '\tctx.lr = 0x84BFDC04;\n\tsub_84848548(ctx, base);\n'
         '\tCh2k8ConsiderBootDemoTeam(base, ctx.r3.u32);'),
        ('loc_84BFDC9C:\n\t// cmplwi cr6,r27,0',
         'loc_84BFDC9C:\n\tCh2k8CommitBootDemoTeams(ctx, base);\n'
         '\t// cmplwi cr6,r27,0'),
    ),
}


def prepare_directory(generated: Path) -> int:
    found = set()
    updates = {}
    for path in sorted(generated.glob('*_recomp.*.cpp')):
        source = patched = path.read_text()
        for function, replacements in PATCHES.items():
            signature = f'DEFINE_REX_FUNC({function}) {{\n'
            if signature not in patched:
                continue
            if function in found or patched.count(signature) != 1:
                raise ValueError(f'Duplicate boot demo function {function}')
            found.add(function)
            start = patched.index(signature)
            end = patched.index('\n}\n', start)
            body = patched[start:end]
            for original, replacement in replacements:
                if body.count(replacement) == 1:
                    continue
                if body.count(original) != 1:
                    raise ValueError(f'Boot demo patch site changed in {function}; re-audit required')
                body = body.replace(original, replacement, 1)
            patched = patched[:start] + body + patched[end:]
            if INCLUDE not in patched:
                patched = INCLUDE + patched
        if patched != source:
            updates[path] = patched
    if missing := PATCHES.keys() - found:
        raise ValueError(f'Missing boot demo functions: {", ".join(sorted(missing))}')
    for path, source in updates.items():
        path.write_text(source, newline='\n')
    return len(updates)
