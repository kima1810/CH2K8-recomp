"""Local, width-preserving optimizations for exact ReXGlue emission shapes."""

from collections import Counter
import re


FUNCTION = re.compile(r"^DEFINE_REX_FUNC\((\w+)\) \{\n[\s\S]+?^\}", re.M)

WORD_ROTATE = re.compile(
    r"__builtin_rotateleft64\(ctx\.(r(?:[0-9]|[12][0-9]|3[01]))\.u32 "
    r"\| \(ctx\.\1\.u64 << 32\), ([0-9]+)\)(?= & (0x[0-9A-Fa-f]+)(?![\w']))"
)

EA = r"\tea = \(ctx\.r\d+\.u32(?: \+ ctx\.r\d+\.u32)?\) & ~0xF;\n"
VREG = r"v(?:[0-9]|[1-9][0-9]|1[01][0-9]|12[0-7])"
REVERSE = "simde_mm_load_si128((simde__m128i*)VectorMaskL)"
RAW_LOAD = "simde_mm_load_si128((simde__m128i*)REX_RAW_ADDR(ea))"

VECTOR_COPY = re.compile(
    rf"(?P<load>\t// lvx(?:128)? (?P<reg>{VREG}),[^\n]+\n{EA})"
    rf"\tsimde_mm_store_si128\(\(simde__m128i\*\)ctx\.(?P=reg)\.u8, simde_mm_shuffle_epi8"
    rf"\({re.escape(RAW_LOAD)}, {re.escape(REVERSE)}\)\);\n"
    rf"(?P<store>\t// stvx(?:128)? (?P=reg),[^\n]+\n{EA})"
    rf"\tsimde_mm_store_si128\(\(simde__m128i\*\)REX_RAW_ADDR\(ea\), simde_mm_shuffle_epi8"
    rf"\(simde_mm_load_si128\(\(simde__m128i\*\)ctx\.(?P=reg)\.u8\), {re.escape(REVERSE)}\)\);"
)


def narrow_word_rotates(body):
    hits = 0

    def replace(match):
        nonlocal hits
        register, distance, mask = match.groups()
        distance, mask = int(distance), int(mask, 16)
        # A duplicated 32-bit word rotated in 64 bits has the exact 32-bit
        # result in its low half. Single-sided masks already compile as shifts.
        if not (0 < distance < 32 and mask <= 0xFFFFFFFF):
            return match[0]
        wrap = (1 << distance) - 1
        if not (mask & wrap and mask & ~wrap):
            return match[0]
        hits += 1
        return f"__builtin_rotateleft32(ctx.{register}.u32, {distance})"

    return WORD_ROTATE.sub(replace, body), hits


def fuse_vector_copies(body):
    def replace(match):
        # LVX and STVX reverse all 16 bytes using the first VectorMaskL row.
        # Keep the architectural register store, but carry the original bytes
        # to the immediately following guest store.
        return (
            f"{match['load']}\t{{\n"
            f"\t\tconst auto ch2k8_raw = {RAW_LOAD};\n"
            f"\t\tsimde_mm_store_si128((simde__m128i*)ctx.{match['reg']}.u8, "
            "simde_mm_shuffle_epi8(ch2k8_raw, "
            "simde_mm_set_epi8(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)));\n"
            f"{match['store']}"
            "\t\tsimde_mm_store_si128((simde__m128i*)REX_RAW_ADDR(ea), ch2k8_raw);\n"
            "\t}"
        )

    return VECTOR_COPY.subn(replace, body)


def linearize_partial_stores(body):
    # Each partial store stays in one aligned 16-byte block. The address bias
    # and the 32-bit wrap boundary are both aligned to more than 16 bytes.
    # Keep the original byte accesses, including STVRX's descending order.
    hits = 0
    directions = (
        ("stvlx", r"\(16 - \(ea & 0xF\)\)", "ea + i", "15 - i", "i"),
        ("stvrx", r"\(ea & 0xF\)", "ea - i - 1", "i", "-static_cast<ptrdiff_t>(i) - 1"),
    )
    for opcode, count, address, lane, offset in directions:
        pattern = (
            rf"(?P<head>\t// {opcode} (?P<reg>{VREG}),[^\n]+\n\tea = [^\n;]+;\n)"
            rf"\t(?P<loop>for \(size_t i = 0; i < {count}; i\+\+\))\n"
            rf"\t\tREX_STORE_U8\({re.escape(address)}, ctx\.(?P=reg)\.u8\[{re.escape(lane)}\]\);"
        )

        def replace(match):
            return (
                f"{match['head']}\t{{\n"
                "\t\tauto* const ch2k8_destination = reinterpret_cast<volatile uint8_t*>(REX_RAW_ADDR(ea));\n"
                f"\t\t{match['loop']}\n"
                f"\t\t\tch2k8_destination[{offset}] = ctx.{match['reg']}.u8[{lane}];\n"
                "\t}"
            )

        body, applied = re.subn(pattern, replace, body)
        hits += applied
    return body, hits


PASSES = {
    "word-rotates": narrow_word_rotates,
    "vector-copies": fuse_vector_copies,
    "partial-stores": linearize_partial_stores,
}


def optimize_source(source, eligible, disabled=()):
    counts = Counter()

    def optimize(match):
        body = match[0]
        if eligible(match[1], body):
            for name, transform in PASSES.items():
                if name not in disabled:
                    body, count = transform(body)
                    if count:
                        counts[name] += count
        return body

    return FUNCTION.sub(optimize, source), counts
