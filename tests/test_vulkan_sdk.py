import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import prepare_vulkan_sdk as sdk


def test_prepare_sdk_materializes_windows_links_and_forwards_refresh(tmp_path, monkeypatch):
    dependency = tmp_path/'thirdparty/libmspack'
    link = dependency/'cabextract/mspack/test.c'
    target = dependency/'libmspack/mspack/test.c'
    link.parent.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    link.write_text('../../libmspack/mspack/test.c')
    target.write_text('int original_dependency_code;\n')
    window = tmp_path/'src/ui/window_sdl.cpp'
    window.parent.mkdir(parents=True)
    window.write_text('SDL_GetClosestFullscreenDisplayMode(display, width, height, 0.0f, true, &mode)')
    dispatcher = tmp_path/'src/system/function_dispatcher.cpp'
    dispatcher.parent.mkdir(parents=True)
    dispatcher.write_text(
        '  REX_FATAL("Call to invalid or unregistered function at guest address 0x{:08X}",\n'
        '            ctx.last_indirect_target);',
        encoding='utf-8',
    )

    def git_output(args, **kwargs):
        if 'rev-parse' in args:
            return sdk.PIN
        if 'ls-files' in args:
            return '120000 test 0\tcabextract/mspack/test.c\n'
        if 'show' in args:
            return '../../libmspack/mspack/test.c'
        raise AssertionError(args)

    monkeypatch.setattr(sdk.subprocess, 'check_output', git_output)
    cmake = tmp_path / 'CMakeLists.txt'
    cmake.write_text('\n'.join(
        f'set(CMAKE_{kind}_OUTPUT_DIRECTORY "${{REXGLUE_ROOT}}/out/${{REX_PLATFORM}}")'
        for kind in ('RUNTIME', 'LIBRARY', 'ARCHIVE')
    ))
    # Only imported patches require a complete SDK source tree.
    for name, step in vars(sdk).items():
        if name.startswith('prepare_') and step.__module__ != sdk.__name__:
            monkeypatch.setattr(sdk, name, lambda source: None)
    sdk.prepare(tmp_path)
    outputs = cmake.read_text()
    assert outputs.count('"${REXGLUE_OUTPUT_DIRECTORY}"') == 3
    detailed = dispatcher.read_text(encoding='utf-8')
    assert 'guest LR=0x{:08X}, CTR=0x{:08X}, SP=0x{:08X}' in detailed
    assert link.read_bytes() == target.read_bytes()
    assert 'float(REXCVAR_GET(video_mode_refresh_rate))' in window.read_text()
    expected = window.read_bytes()
    sdk.prepare(tmp_path)
    assert cmake.read_text() == outputs
    assert window.read_bytes() == expected
    assert dispatcher.read_text(encoding='utf-8') == detailed
    assert target.read_text() == 'int original_dependency_code;\n'


def test_prepare_sdk_rejects_unreviewed_revision_before_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(sdk.subprocess, 'check_output', lambda *a, **k: 'different-commit')
    with pytest.raises(ValueError, match='Expected pinned SDK'):
        sdk.prepare(tmp_path)
    assert list(tmp_path.iterdir()) == []
