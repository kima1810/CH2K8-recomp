"""Run ReXGlue without making an unchanged manifest newer than its outputs."""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
from pathlib import Path

from bulk_fill_codegen import prepare_directory as prepare_bulk_fill
from fix_codegen import correct_directory
from general_codegen import PASSES
from optimize_codegen import optimize_directory, optimize_general_directory
from gpu_wait_codegen import prepare_directory as prepare_gpu_wait
from boot_demo_codegen import prepare_directory as prepare_boot_demo
from parallel_animation_codegen import prepare_directory as prepare_parallel_animation
from geometry_jobs_codegen import prepare_directory as prepare_geometry_jobs


def run_codegen(executable: Path, manifest: Path, generated: Path | None = None,
                enabled_passes=()) -> int:
    original = manifest.read_bytes()
    metadata = manifest.stat()
    previous = {}
    if generated:
        for path in generated.glob("*.cpp"):
            previous[path] = (hashlib.sha256(path.read_bytes()).digest(), path.stat())
    command = [str(executable), "codegen", str(manifest)]
    pass_marker = generated / ".ch2k8-general-codegen" if generated else None
    if enabled_passes or (pass_marker and pass_marker.exists()):
        # Recover the SDK bodies when enabling, changing or removing passes.
        command.append("--ignore-stamp")
    result = subprocess.run(command, check=False)
    if result.returncode == 0:
        if generated:
            total, changed = correct_directory(generated)
            print(f"vupkd3d128: corrected {total} expressions in {changed} files", flush=True)
            optimized = optimize_directory(generated)
            print(f"hot functions: prepared {optimized} paired pack sites", flush=True)
            gpu_waits=prepare_gpu_wait(generated)
            print(f"GPU progress waits: prepared {gpu_waits} files",flush=True)
            boot_demo = prepare_boot_demo(generated)
            print(f"Boot demo benchmark: prepared {boot_demo} files", flush=True)
            prepare_parallel_animation(generated)
            prepare_geometry_jobs(generated)
            prepare_bulk_fill(generated)
            if enabled_passes:
                pass_marker.write_text("\n".join(enabled_passes), encoding="utf-8")
                disabled = PASSES.keys() - set(enabled_passes)
                for name, count in optimize_general_directory(generated, disabled).items():
                    print(f"generated code: {name} applied at {count} sites", flush=True)
            else:
                pass_marker.unlink(missing_ok=True)
            # The SDK can rewrite a corrected file back to the broken form.
            # If correction restores identical bytes, avoid a pointless rebuild.
            for path, (digest, stat) in previous.items():
                if path.exists() and hashlib.sha256(path.read_bytes()).digest() == digest:
                    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        if manifest.read_bytes() == original:
            os.utime(manifest, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("generated", type=Path, nargs="?")
    parser.add_argument("--enable-pass", action="append", default=[], choices=PASSES)
    args = parser.parse_args()
    if args.enable_pass and not args.generated:
        parser.error("--enable-pass requires the generated output directory")
    return run_codegen(args.executable.resolve(), args.manifest.resolve(),
                       args.generated.resolve() if args.generated else None, args.enable_pass)


if __name__ == "__main__":
    raise SystemExit(main())
