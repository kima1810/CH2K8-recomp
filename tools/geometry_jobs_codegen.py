"""Install the retail CH2K8 model leases and the native queue consumer."""

import hashlib
import re
from pathlib import Path

INCLUDE = '#include "geometry_workers.h"\n'
MARKER = "  // CH2K8 geometry ownership\n"
WINDOWS = "#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))\n"
SETTERS = {
    "sub_84725410": "r4",
    "sub_84725520": "r3",
    "sub_847272F8": "r3",
    "sub_84727300": "r3",
}
WORKER = "sub_847269E0"
INLINE = "sub_84726920"
PATCHED = set(SETTERS) | {WORKER, INLINE}
PINNED = {
    "sub_84722C20": "5499aa4ef0d3fe69da6a3c02c2b3283e5d4fa34d6166f5f41e8f9743ef7c4402",
    "sub_84723450": "f90acf133208c294e292fadce8839b45012482d20fbd145d558e79870226df02",
    "sub_84723778": "af67d6593c83b2db7cba3f2d04ca36c2b9ea91a016e059dbfe28e8063a7d193d",
    "sub_84723CC0": "6d5e9992a28f22d8ee7966b3d294748e7b3367df1dba7e9ecee3eef664ff0ecc",
    "sub_84724268": "1f3c15012d73f0075adb444b813b179a0560186ee097b3c8c501d9400e5a3b22",
    "sub_84724930": "de8ab50f1950fcefdaf4fc6474bffe0da9c9310847322e3f0f0fe878876cfc57",
    "sub_847252A0": "b389990559625d14c599f48e80187acf3f776008aaaae64ef1ee96680718e5c5",
    "sub_847253B0": "0999da96e1e4e79ab1b0d9d2703e52057d06a1702401c85e43717af44635ddf6",
    "sub_84725410": "901c842dac6de145f99dbaab6a83e9154482f1371def7d41e694d1884b8245f4",
    "sub_84725520": "dbac43db5f5adf51a7e34d37cf79ea56bf0dc789e600ed10a95651094307a1c3",
    "sub_84725580": "2e15892b39f69a01d5194a2c667fc2791d4bed5d38fc64cd207e9066831dc296",
    "sub_847259A0": "0484db1c56bc429e9378258a31638621ae215cb79c4cda2cd38a031784793cd7",
    "sub_847259D0": "08d4254616c268b0427d0d2d4fe1f020a2c3f88f15a024409e4aa2043f92ea07",
    "sub_84726920": "0f34027176b705266c19e73cb310945d48e44c2257b234915e965298baa48363",
    "sub_847269E0": "a2acb9d73a3d03d8c8b8ab72f36e20aece605d98faa1118b79843f0f9f15f1d4",
    "sub_84726B68": "b3a744a1ebae2085ae537062c29e4930c378b4aadeca8a9a61f25d9f92d531bb",
    "sub_84726C08": "77990c0801e16a01336696a3fea26b95b80629f45ac00cb1e7371c01c1885c52",
    "sub_84726D60": "1988d081e57aca2f018080f131acd10cb16057e30c370b532432558e77c1950c",
    "sub_847272F8": "2d8ab969a8d1109485d56984506a68746a677488f601e40902a1dafbc60b052c",
    "sub_84727300": "958bc4bd7213c35382c3184f2c9acbc9b704d75054522af30b2ff79cf16fc74d",
    "sub_84D5D578": "037f47987f6734a20f2cf3184751d9d7bbdac6f64a7aec344384ac89866df7aa",
}
SIGNATURE = re.compile(r"^DEFINE_REX_FUNC\((\w+)\) \{\n[\s\S]+?^\}", re.M)


def guarded(code):
    return WINDOWS + code + "#endif\n"


def replace_once(body, old, new):
    if body.count(old) != 1:
        raise ValueError(f"Geometry hook site changed: {old}")
    return body.replace(old, new, 1)


def patch_body(name, body):
    if name in SETTERS:
        body = replace_once(body, "\tREX_FUNC_PROLOGUE();\n", "\tREX_FUNC_PROLOGUE();\n" + MARKER
                            + guarded(f"  const Ch2k8GeometryModelLease lease(ctx.{SETTERS[name]}.u32);\n"))
        if name == "sub_84725410":
            store = "\tREX_STORE_U32(ctx.r31.u32 + 120, ctx.r11.u32);\n"
            body = replace_once(body, store, store + guarded(
                "  Ch2k8RememberGeometryModel(ctx.r31.u32);\n"))
        return body

    if name == WORKER:
        body = replace_once(body, "\tuint32_t ea{};\n", "\tuint32_t ea{};\n" + MARKER
                            + guarded("  bool parallel_available = false;\n"))
        body = replace_once(body, "loc_84726A58:\n", guarded(
            "  Ch2k8BeginNativeGeometryBatch();\n  parallel_available = true;\n") +
            "loc_84726A58:\n" + guarded(
                "  if (parallel_available) {\n"
                "    if (Ch2k8RunNativeGeometry(ctx, base)) goto loc_84726A58;\n"
                "    parallel_available = false;\n"
                "  }\n"))
        stop = "loc_84726AFC:\n"
        completion = stop + guarded("  Ch2k8EndNativeGeometryBatch(ctx.r27.u32);\n")
    else:
        body = replace_once(body, "loc_84726934:\n", MARKER + guarded(
                            "  const Ch2k8InlineGeometryLease inline_consumer;\n") + "loc_84726934:\n")
        stop = "loc_847269D8:\n"
        completion = stop

    # Every branch out of this scope releases the model, including jobs that
    # update a palette without generating a vertex buffer.
    body = replace_once(body, "\t// lwz r11,36(r31)\n", "  {\n" + guarded(
        "  const Ch2k8GeometryModelLease lease(REX_LOAD_U32(ctx.r31.u32 + 4));\n") +
        "\t// lwz r11,36(r31)\n")
    return replace_once(body, stop, "  }\n" + completion)


def prepare_directory(directory):
    matched = {}
    for path in directory.glob("*_recomp.*.cpp"):
        source = path.read_text(encoding="utf-8")
        for match in SIGNATURE.finditer(source):
            name = match[1]
            if name not in PINNED:
                continue
            if name in matched:
                raise ValueError(f"Duplicate geometry function {name}")
            matched[name] = (path, match[0])

    changed = [name for name, (_, body) in matched.items()
               if MARKER not in body and hashlib.sha256(body.encode()).hexdigest() != PINNED[name]]
    missing = PINNED.keys() - matched.keys()
    if changed or missing:
        if any(MARKER in body for _, body in matched.values()):
            raise ValueError("Geometry changed after hooks were prepared. Regenerate all guest units.")
        print("Geometry jobs: emitted build differs from the audit, keeping guest scheduling", flush=True)
        return 0

    sources = {}
    for name in sorted(PATCHED):
        path, body = matched[name]
        if MARKER in body:
            continue
        source = sources.get(path)
        if source is None:
            source = path.read_text(encoding="utf-8")
        source = replace_once(source, body, patch_body(name, body))
        sources[path] = source if source.startswith(INCLUDE) else INCLUDE + source
    for path, source in sources.items():
        path.write_text(source, encoding="utf-8", newline="\n")
    return len(sources)
