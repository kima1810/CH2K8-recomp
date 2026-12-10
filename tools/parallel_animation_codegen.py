"""Expose the checked animation blend groups as independent native jobs."""

import hashlib
import re

BODY = "6ec8464bda07d10c4d18ef48ab25a6bec59120efa7ada8f8dd6b5717e8c98add"
SIGNATURE = "DEFINE_REX_FUNC(sub_84D1EF38) {"
MARKER = "// CH2K8 ordered animation jobs"
ENTRY = "loc_84D1F038:"
FINISH = "\t// addi r19,r19,-1"


def destination(line):
    match = re.match(r"\s*ctx\.(\w+)(?:\.\w+)? = ", line)
    if match:
        return match[1]
    match = re.match(r"\s*simde_mm_store_\w+\([^,]*ctx\.(v\d+)\.", line)
    if match:
        return match[1]
    if "ctx.cr6.compare<" in line:
        return "cr6"
    if "ctx.fpscr." in line:
        return "fpscr"
    return None


def patch_source(source):
    if SIGNATURE not in source or MARKER in source:
        return source
    start = source.index(SIGNATURE)
    end = source.index("\n}\n", start) + 3
    body = source[start:end]
    if hashlib.sha256(body.encode()).hexdigest() != BODY:
        print("Animation groups: generated body changed, keeping serial execution", flush=True)
        return source
    group = body[body.index(ENTRY):body.index(FINISH)]
    lines = group.splitlines()
    fields = sorted({field for line in lines if (field := destination(line))})
    if len(fields) > 64:
        raise ValueError("Animation group register mask no longer fits")
    bits = {field: 1 << i for i, field in enumerate(fields)}

    emitted = []
    for line in lines:
        if line.startswith(ENTRY):
            continue
        field = destination(line)
        if field == "fpscr":
            enabled = "true" if ".enableFlushMode()" in line else "false"
            line = f"\tjob.SetFlush({enabled});"
        if line.lstrip().startswith('simde_mm_store_') and 'REX_RAW_ADDR' in line.split(',', 1)[0]:
            line = line.replace('REX_RAW_ADDR(ea)', 'job.Output(ea)', 1)
        for old, new in {
            "REX_RAW_ADDR(": "job.Address(base, ",
            "REX_LOAD_U16(": "job.Read<uint16_t>(base, ",
            "REX_LOAD_U32(": "job.Read<uint32_t>(base, ",
            "REX_STORE_U8(": "job.Store<uint8_t>(base, ",
            "REX_STORE_U32(": "job.Store<uint32_t>(base, ",
        }.items():
            line = line.replace(old, new)
        emitted.append(line)
        if field:
            emitted.append(f"\twrites |= UINT64_C({bits[field]});")
    merge = [
        f"  if (job.writes & UINT64_C({bit})) ctx.{field} = job.context.{field};"
        for field, bit in bits.items()
    ]
    # Nonlocal branches and guest calls are excluded by the exact body pin.
    helper = (
        f'{MARKER}\n'
        'static void Ch2k8BlendAnimationGroup(Ch2k8AnimationJob& job, uint8_t* base) {\n'
        '  PPCContext& ctx = job.context;\n'
        '  PPCRegister temp{};\n'
        '  uint32_t ea{};\n'
        '  uint64_t writes = 0;\n'
        + "\n".join(emitted) + '\n  job.writes = writes;\n}\n\n'
        'static void Ch2k8MergeAnimationGroup(PPCContext& ctx, const Ch2k8AnimationJob& job) {\n'
        + "\n".join(merge) + '\n}\n\n'
    )
    entry = (
        '  if (Ch2k8ParallelAnimationGroups(ctx, base, Ch2k8BlendAnimationGroup,\n'
        '                                    Ch2k8MergeAnimationGroup)) goto loc_84D1F528;\n'
    )
    body = body.replace(ENTRY, entry + ENTRY, 1)
    return '#include "parallel_animation.h"\n' + source[:start] + helper + body + source[end:]


def prepare_directory(directory):
    for path in directory.glob("*_recomp.*.cpp"):
        original = path.read_text(encoding="utf-8")
        if SIGNATURE not in original:
            continue
        replacement = patch_source(original)
        if replacement != original:
            path.write_text(replacement, encoding="utf-8", newline="\n")
        return
