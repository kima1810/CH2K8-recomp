import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import run_codegen
from boot_demo_codegen import PATCHES, prepare_directory as prepare_boot_demo


@pytest.mark.parametrize("changed,returncode", [(False, 0), (True, 0), (False, 1)])
def test_manifest_timestamp_is_preserved_only_for_successful_noop(tmp_path, monkeypatch, changed, returncode):
    manifest = tmp_path / "project.toml"
    manifest.write_text('[project]\nsdk_version = "0.10.0"\n')
    before = 1_700_000_000_000_000_000
    after = before + 10_000_000_000
    os.utime(manifest, ns=(before, before))

    def fake_codegen(command, check):
        assert command == ["rexglue.exe", "codegen", str(manifest)]
        assert check is False
        content = manifest.read_text()
        manifest.write_text(content.replace("0.10.0", "0.11.0") if changed else content)
        os.utime(manifest, ns=(after, after))
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(run_codegen.subprocess, "run", fake_codegen)
    assert run_codegen.run_codegen(Path("rexglue.exe"), manifest) == returncode
    assert manifest.stat().st_mtime_ns == (before if not changed and returncode == 0 else after)
    assert ('"0.11.0"' in manifest.read_text()) is changed


@pytest.mark.parametrize("body_changed", [False, True])
def test_sdk_rewrite_is_corrected_before_comparing_final_output(tmp_path, monkeypatch, body_changed):
    manifest = tmp_path / "project.toml"
    manifest.write_text('[project]\nname = "test"\n')
    generated = tmp_path / "generated"
    generated.mkdir()
    source = generated / "test_recomp.0.cpp"
    correct = "temp.s32 = (int64_t(vTemp.u64[0] << 44) >> 44);\n"
    source.write_text(correct)
    before = 1_700_000_000_000_000_000
    os.utime(source, ns=(before, before))

    def fake_codegen(command, check):
        source.write_text(correct.replace("int64_t", "int32_t") + ("// new body\n" if body_changed else ""))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(run_codegen, "prepare_boot_demo", lambda generated: 0)
    monkeypatch.setattr(run_codegen.subprocess, "run", fake_codegen)
    assert run_codegen.run_codegen(Path("rexglue.exe"), manifest, generated) == 0
    assert "int32_t" not in source.read_text()
    assert (source.stat().st_mtime_ns != before) is body_changed
    assert ("// new body" in source.read_text()) is body_changed


def test_boot_demo_patch_is_scoped_idempotent_and_fails_closed(tmp_path):
    files = {}
    for index, (name, replacements) in enumerate(PATCHES.items()):
        path = tmp_path / f"ch2k8_recomp.{index}.cpp"
        source = "\n".join((f"DEFINE_REX_FUNC({name}) {{",
                            *(old for old, _ in replacements), "}\n"))
        path.write_text(source)
        files[name] = (path, source)
    assert prepare_boot_demo(tmp_path) == len(PATCHES)
    assert prepare_boot_demo(tmp_path) == 0
    for name, (path, _) in files.items():
        assert all(new in path.read_text() for _, new in PATCHES[name])
    selector, source = files["sub_84BFDBD0"]
    selector.write_text(source.replace("0x84BFDC04", "0x84BFDC08"))
    with pytest.raises(ValueError, match="patch site changed"):
        prepare_boot_demo(tmp_path)
def test_bulk_fill_codegen_retains_the_guest_loop_and_requires_the_pinned_body(tmp_path, monkeypatch):
    import hashlib

    import bulk_fill_codegen

    path = tmp_path / "test_recomp.0.cpp"
    original = (
        "DEFINE_REX_FUNC(sub_84DF28D0) {\n"
        "loc_84DF2908:\n"
        "\tREX_STORE_U32(ctx.r6.u32, ctx.r4.u32);\n"
        "loc_84DF2920:\n"
        "\treturn;\n"
        "}\n"
    )
    path.write_text(original)
    assert not bulk_fill_codegen.prepare_directory(tmp_path)
    assert path.read_text() == original

    fingerprint = hashlib.sha256(original.rstrip("\n").encode()).hexdigest()
    monkeypatch.setattr(bulk_fill_codegen, "FINGERPRINT", fingerprint)
    assert bulk_fill_codegen.prepare_directory(tmp_path)
    prepared = path.read_text()
    assert prepared.count("Ch2k8TryBulkFill(") == 1
    assert prepared.index("Ch2k8TryBulkFill(") < prepared.index("loc_84DF2908:")
    assert prepared[prepared.index("loc_84DF2908:"):] == original[original.index("loc_84DF2908:"):]
    assert not bulk_fill_codegen.prepare_directory(tmp_path)
    assert path.read_text() == prepared
