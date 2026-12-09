import hashlib
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import guest_cpu_codegen as cpu


def test_guest_cpu_register_region_is_pinned_and_has_one_writeback(tmp_path, monkeypatch):
    region = "loc_84D2109C:\n\tctx.r5.u64 = ctx.r3.u64;\n"
    end = "\t// blr \n"
    digest = hashlib.sha256(region.encode()).hexdigest()
    monkeypatch.setitem(cpu.REGIONS, "84D21098", ("loc_84D2109C:\n", end, digest))
    original = "DEFINE_REX_FUNC(sub_84D21098) {\n" + region + end + "\treturn;\n}\n"
    source = tmp_path / "ch2k8_recomp.1.cpp"
    source.write_text(original)

    assert cpu.prepare_directory(tmp_path) == 1
    patched = source.read_text()
    assert "auto local_r3 = ctx.r3;" in patched
    assert "ctx.r5 = local_r5;" in patched
    assert "ctx.r3 = local_r3;" not in patched
    assert cpu.prepare_directory(tmp_path) == 0

    changed = original.replace("ctx.r3.u64", "ctx.r4.u64")
    assert cpu.transform(changed, "84D21098") == changed
    incoming_branch = original.replace("{\n", "{\n\tgoto loc_84D2109C;\n", 1)
    with pytest.raises(ValueError, match="external branch"):
        cpu.transform(incoming_branch, "84D21098")
