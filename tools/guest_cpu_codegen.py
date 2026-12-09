"""Specialize the audited CPU routines used by the game during live play."""

import hashlib
import re

REGIONS = {
    "84D1EF38": ("loc_84D1F038:\n", "loc_84D1F528:\n",
                 "5b8b3bb0f49334ca1d2ad5e2ba8cc3c2d73ee0e0475079b96ab44ce0ca9ec8c5"),
    "84D21098": ("\t// vspltisw v0,1\n", "\t// blr \n",
                 "61ca749cd66e40528bbbcc980ea8976f05473ea9854876a55e282958cfc7a5f4"),
    "84D21160": ("\t// li r8,16\n", "\t// ld r30,-16(r1)\n",
                 "40713b7dd502c375bd2def9fcf50090cd1e1208af65c84f2eaf1cbaf0fa36e23"),
}

INVERSE = "84D5CF00"
INVERSE_HASH = "43d20fb5098480155c9b042f382f8b9f937da96cee9242c8a4d12f7b0c0a85ea"
INVERSE_INCLUDE = '#include "native_transform_inverse.h"\n'
INVERSE_ENTRY = "  if (Ch2k8InvertRigidTransform(ctx, base)) return;\n"

MARKER = "  // CH2K8 native guest register region"
SIG = re.compile(r"^DEFINE_REX_FUNC\(sub_(" + "|".join((*REGIONS, INVERSE)) + r")\) \{\n[\s\S]+?^\}", re.M)
FIELD = re.compile(r"\bctx\.(\w+)\b")
LABEL = re.compile(r"^(loc_\w+):", re.M)
BRANCH = re.compile(r"\bgoto (loc_\w+);")
WRITE = re.compile(
    r"^\s*(?:(?:--|\+\+)ctx\.(\w+)|"
    r"ctx\.(\w+)(?:\.\w+(?:\[[^\]]+\])?)?(?:\s+[+\-*/&^|]?=|\.(?:compare|enableFlushMode|disableFlushMode)\b)|"
    r"simde_mm_store_\w+\((?:\([^,]+\))?ctx\.(\w+)\.)",
    re.M,
)


def localize_region(region):
    registers = sorted(set(FIELD.findall(region)))
    written = sorted({field for match in WRITE.findall(region) for field in match if field})
    declarations = "".join(f"    auto local_{r} = ctx.{r};\n" for r in registers)
    writeback = "".join(f"    ctx.{r} = local_{r};\n" for r in written)
    native = FIELD.sub(r"local_\1", region)
    return f"{MARKER}\n  {{\n" + declarations + native + writeback + "  }\n"


def transform(body, name):
    if name == INVERSE:
        if hashlib.sha256(body.encode()).hexdigest() != INVERSE_HASH:
            return body
        return body.replace("\tREX_FUNC_PROLOGUE();\n",
                            "\tREX_FUNC_PROLOGUE();\n" + INVERSE_ENTRY, 1)
    if MARKER in body:
        return body
    start, finish, digest = REGIONS[name]
    first = body.find(start)
    last = body.find(finish, first + len(start))
    if first < 0 or last < 0:
        return body
    region = body[first:last]
    if hashlib.sha256(region.encode()).hexdigest() != digest:
        return body
    labels = set(LABEL.findall(region))
    if set(BRANCH.findall(region)) - labels or set(BRANCH.findall(body[:first] + body[last:])) & labels:
        raise ValueError(f"Guest register region in {name} has an external branch")
    if re.search(r"\bctx\b(?!\.)", region):
        raise ValueError(f"Guest register region in {name} uses the whole context")
    if re.search(r"\b(?:return|REX_CALL\w*|(?:sub_|__save|__rest)\w+\()", region):
        raise ValueError(f"Guest register region in {name} has a call or return")
    return body[:first] + localize_region(region) + body[last:]


def prepare_directory(directory):
    changed = 0
    for path in directory.glob("*_recomp.*.cpp"):
        source = path.read_text(encoding="utf-8")
        result = SIG.sub(lambda match: transform(match[0], match[1]), source)
        if INVERSE_ENTRY in result and INVERSE_INCLUDE not in result:
            # The helper uses the guest memory and context definitions from the PCH.
            result, includes = re.subn(r'^#include "[^"\n]+_funcs\.\d+\.h"\n',
                                       lambda match: match[0] + INVERSE_INCLUDE, result,
                                       count=1, flags=re.M)
            if not includes:
                raise ValueError(f"Missing generated guest header in {path}")
        if result != source:
            path.write_text(result, encoding="utf-8", newline="\n")
            changed += 1
    return changed
