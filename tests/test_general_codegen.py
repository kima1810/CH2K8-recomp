import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from general_codegen import PASSES, optimize_source


ROTATE = "\tctx.r4.u64 = __builtin_rotateleft64(ctx.r3.u32 | (ctx.r3.u64 << 32), 13) & 0xFFFFFFFF;\n"
MASK = "simde_mm_load_si128((simde__m128i*)VectorMaskL)"
VECTOR_COPY = (
    "\t// lvx128 v2,r0,r3\n"
    "\tea = (ctx.r3.u32) & ~0xF;\n"
    "\tsimde_mm_store_si128((simde__m128i*)ctx.v2.u8, "
    f"simde_mm_shuffle_epi8(simde_mm_load_si128((simde__m128i*)REX_RAW_ADDR(ea)), {MASK}));\n"
    "\t// stvx128 v2,r4,r5\n"
    "\tea = (ctx.r4.u32 + ctx.r5.u32) & ~0xF;\n"
    "\tsimde_mm_store_si128((simde__m128i*)REX_RAW_ADDR(ea), "
    f"simde_mm_shuffle_epi8(simde_mm_load_si128((simde__m128i*)ctx.v2.u8), {MASK}));\n"
)
LEFT = (
    "\t// stvlx v2,0,r3\n"
    "\tea = ctx.r3.u32;\n"
    "\tfor (size_t i = 0; i < (16 - (ea & 0xF)); i++)\n"
    "\t\tREX_STORE_U8(ea + i, ctx.v2.u8[15 - i]);\n"
)
RIGHT = (
    "\t// stvrx v2,0,r3\n"
    "\tea = ctx.r3.u32;\n"
    "\tfor (size_t i = 0; i < (ea & 0xF); i++)\n"
    "\t\tREX_STORE_U8(ea - i - 1, ctx.v2.u8[i]);\n"
)


def generated(body):
    return "DEFINE_REX_FUNC(sub_00010000) {\n" + body + "\treturn;\n}\n"


def eligible(name, body):
    return True


def test_passes_compose_and_disable_independently():
    unit = generated(ROTATE + VECTOR_COPY + LEFT + RIGHT)
    expected = {"word-rotates": 1, "vector-copies": 1, "partial-stores": 2}
    optimized, counts = optimize_source(unit, eligible)
    assert counts == expected
    assert optimize_source(optimized, eligible) == (optimized, {})
    for name in PASSES:
        _, counts = optimize_source(unit, eligible, {name})
        assert counts == {key: value for key, value in expected.items() if key != name}
    assert optimize_source(unit, lambda name, body: False) == (unit, {})


@pytest.mark.parametrize("invalid", [
    ROTATE.replace("0xFFFFFFFF", "0x1FFFFFFFF"),
    ROTATE.replace("0xFFFFFFFF", "0xFFFFFFFF'FF"),
    ROTATE.replace("0xFFFFFFFF", "0x00001FFF"),
    ROTATE.replace("ctx.r3.u64 <<", "ctx.r2.u64 <<"),
    ROTATE.replace(", 13)", ", 35)"),
    VECTOR_COPY.replace("\t// stvx128", "loc_0001000C:\n\t// stvx128"),
    VECTOR_COPY.replace("\t// stvx128", "\tsub_00010008(ctx, base);\n\t// stvx128"),
    VECTOR_COPY.replace("v2,r4,r5", "v3,r4,r5"),
    LEFT.replace("REX_STORE_U8", "REX_MM_STORE_U8"),
    RIGHT.replace("ea - i - 1", "ea + i"),
])
def test_unverified_sequences_keep_their_original_code(invalid):
    unit = generated(invalid)
    assert optimize_source(unit, eligible) == (unit, {})


def test_data_and_store_order_are_retained():
    result, counts = optimize_source(generated(VECTOR_COPY + LEFT + RIGHT), eligible)
    assert counts == {"vector-copies": 1, "partial-stores": 2}
    assert result.count("simde_mm_shuffle_epi8(") == 1
    assert result.index("ctx.v2.u8, simde_mm_shuffle_epi8") < result.index("// stvx128")
    assert "REX_RAW_ADDR(ea), ch2k8_raw" in result
    assert "ch2k8_destination[i] = ctx.v2.u8[15 - i]" in result
    assert "ch2k8_destination[-static_cast<ptrdiff_t>(i) - 1] = ctx.v2.u8[i]" in result


def test_word_rotate_matches_duplicate_word_at_all_distances():
    rng = random.Random(23)
    for distance in range(1, 32):
        for value in (0, (1 << 64) - 1, *(rng.getrandbits(64) for _ in range(128))):
            word = value & 0xFFFFFFFF
            pair = (word << 32) | word
            reference = ((pair << distance) | (pair >> (64 - distance))) & 0xFFFFFFFF
            assert reference == ((word << distance) | (word >> (32 - distance))) & 0xFFFFFFFF


def test_general_passes_can_be_enabled_and_removed_without_a_stale_sdk_stamp(tmp_path, monkeypatch):
    import run_codegen

    manifest = tmp_path / "project.toml"
    manifest.write_text('[project]\nname = "test"\n')
    directory = tmp_path / "generated"
    directory.mkdir()
    source = directory / "test_recomp.0.cpp"
    original = generated(ROTATE + VECTOR_COPY)

    def generate(command, check):
        assert command[-1] == "--ignore-stamp"
        assert not check
        source.write_text(original, encoding="utf-8")
        return type("Completed", (), {"returncode": 0})()

    monkeypatch.setattr(run_codegen.subprocess, "run", generate)
    # The synthetic translation unit contains no title-specific benchmark or job sites.
    for step in ("prepare_boot_demo", "prepare_parallel_animation", "prepare_geometry_jobs", "prepare_bulk_fill"):
        monkeypatch.setattr(run_codegen, step, lambda directory: 0)
    assert run_codegen.run_codegen(Path("rexglue.exe"), manifest, directory, ("word-rotates",)) == 0
    assert "__builtin_rotateleft32(" in source.read_text()
    assert VECTOR_COPY in source.read_text()
    assert run_codegen.run_codegen(Path("rexglue.exe"), manifest, directory) == 0
    assert source.read_text() == original
    assert not (directory / ".ch2k8-general-codegen").exists()
