"""Use a native word fill for the audited retail CH2K8 RAM fill loop."""

import hashlib
import re


HEADER = '#include "native_bulk_fill.h"\n'
MARKER = "  // CH2K8 native guest RAM fill\n"
FILL = re.compile(r"^DEFINE_REX_FUNC\(sub_84DF28D0\) \{\n[\s\S]+?^\}", re.M)
FINGERPRINT = "6cc371ba586b9573049b7613003ae056218918838020221cbfe26a87b9c56847"
BULK_LOOP = "loc_84DF2908:\n"
NATIVE_FILL = MARKER + """#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))
  if (ctx.ctr.u32 >= 8) {
    const uint32_t bytes = ctx.ctr.u32 * 16;
    if (Ch2k8TryBulkFill(base, ctx.r6.u32, ctx.r4.u32, bytes)) {
      ctx.r6.u64 += bytes;
      ctx.ctr.u64 = 0;
      goto loc_84DF2920;
    }
  }
#endif
"""


def prepare_directory(directory):
    for path in directory.glob("*_recomp.*.cpp"):
        source = path.read_text(encoding="utf-8")
        match = FILL.search(source)
        if not match:
            continue
        body = match[0]
        if hashlib.sha256(body.encode()).hexdigest() != FINGERPRINT:
            return False
        # The original word loop only advances the destination and exhausts
        # CTR. Keep its alignment prologue and remainder stores intact.
        native = body.replace(BULK_LOOP, NATIVE_FILL + BULK_LOOP, 1)
        updated = HEADER + source[:match.start()] + native + source[match.end():]
        path.write_text(updated, encoding="utf-8", newline="\n")
        return True
    return False
