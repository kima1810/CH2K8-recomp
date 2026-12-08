import json
import shutil
import subprocess
import sys
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
from summarize_gpu_run import compare_gamma_resolve_frames, summarize_run, inspect_native_readback


@pytest.mark.parametrize('mode, flag', [
    ('refresh', '--clear_memory_page_state'),
    ('retain', '--no-clear_memory_page_state'),
])
def test_d3d12_page_refresh_experiment_selects_existing_coherence_policy(tmp_path, mode, flag):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Requires Windows PowerShell')
    (tmp_path/'default.xex').touch()
    exe = tmp_path/'unused.exe'
    exe.touch()
    command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
               str(ROOT/'tools/benchmark_gpu_path.ps1'), '-ValidateOnly',
               '-GameData', str(tmp_path), '-Executable', str(exe),
               '-SharedPageRefresh', mode]
    result = subprocess.run([*command, '-Profile', 'd3d12-rtv-extent'], check=True,
                            capture_output=True, text=True)
    config = json.loads(result.stdout)
    assert config['shared_page_refresh'] == mode
    assert [arg for arg in config['arguments'] if arg.endswith('clear_memory_page_state')] == [flag]
    vulkan = subprocess.run([*command, '-Profile', 'vulkan-fbo'], capture_output=True, text=True)
    assert vulkan.returncode != 0
    assert 'SharedPageRefresh requires D3D12.' in vulkan.stderr


def test_stock_demo_compares_page_policies_without_holding_tipoff(tmp_path):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Requires Windows PowerShell')
    (tmp_path/'default.xex').touch()
    exe = tmp_path/'unused.exe'
    exe.touch()
    command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
               str(ROOT/'tools/benchmark_gpu_path.ps1'), '-ValidateOnly',
               '-GameData', str(tmp_path), '-Executable', str(exe),
               '-Profile', 'd3d12-rtv-extent', '-SharedPageRefresh', 'compare']
    stock = json.loads(subprocess.run([*command, '-StockDemo'], check=True,
                                     capture_output=True, text=True).stdout)
    assert stock['workload'] == 'stock_attract'
    assert stock['capture_seconds'] == 225
    assert stock['requested_boot_demo_matchup'] is None
    assert {'--no-ch2k8_fixed_boot_demo', '--ch2k8_compare_shared_page_refresh'} <= set(stock['arguments'])
    assert '--ch2k8_fixed_boot_demo' not in stock['arguments']
    held = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    assert held['workload'] == 'held_tipoff'
    assert held['capture_seconds'] == 85
    assert '--ch2k8_fixed_boot_demo' in held['arguments']


def test_page_refresh_summary_uses_cpu_ticks_from_complete_phases(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'started': '2026-12-07T13:00:00-05:00', 'shared_page_refresh': 'compare',
    }))
    (tmp_path/'runtime.log').write_text(
        '[2026-12-07 13:00:01.000] CH2K8 page refresh phase start: phase=0 frame=60 mode=refresh\n'
        '[2026-12-07 13:00:02.000] CH2K8_GPU_MEMORY local_bytes=120 local_budget_bytes=1000 '
        'nonlocal_bytes=30 nonlocal_budget_bytes=500\n'
        '[2026-12-07 13:00:03.000] CH2K8 page refresh phase end: phase=0 frame=180 bytes=12000 '
        'copies=240 vertex_bytes=9600 vertex_copies=120 cpu_ticks=7200000 cpu_sample_valid=true\n'
        '[2026-12-07 13:00:03.500] CH2K8_GPU_MEMORY local_bytes=900 local_budget_bytes=1000 '
        'nonlocal_bytes=400 nonlocal_budget_bytes=500\n'
        '[2026-12-07 13:00:04.000] CH2K8 page refresh phase start: phase=1 frame=240 mode=retain\n'
        '[2026-12-07 13:00:05.000] CH2K8_GPU_MEMORY local_bytes=80 local_budget_bytes=1000 '
        'nonlocal_bytes=20 nonlocal_budget_bytes=500\n'
        '[2026-12-07 13:00:06.000] CH2K8 page refresh phase end: phase=1 frame=360 bytes=6000 '
        'copies=120 vertex_bytes=3600 vertex_copies=60 cpu_ticks=0 cpu_sample_valid=false\n'
        '[2026-12-07 13:00:07.000] CH2K8 page refresh phase start: phase=2 frame=420 mode=refresh\n')
    result = summarize_run(tmp_path, 1, 8)['shared_page_refresh_comparison']
    assert [phase['phase'] for phase in result['phases']] == [0, 1]
    assert result['modes']['refresh']['graphics_cpu_ms_per_frame'] == 6
    assert result['modes']['retain']['graphics_cpu_ms_per_frame'] is None
    assert result['modes']['retain']['vertex_bytes_per_frame'] == 30
    assert result['modes']['refresh']['d3d12_video_memory']['local']['peak_usage_bytes'] == 120
    assert result['modes']['retain']['d3d12_video_memory']['nonlocal']['median_usage_bytes'] == 20


def test_sparse_allocation_summary_separates_startup_from_gameplay(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'started': '2026-12-07T13:00:00-05:00', 'sparse_allocation_mib': 1,
    }))
    (tmp_path/'runtime.log').write_text(
        '[2026-12-07 13:00:01.000] CH2K8 sparse shared memory allocation: 4194304 bytes\n'
        '[2026-12-07 13:00:03.000] CH2K8 sparse shared memory allocation: 4194304 bytes\n'
        '[2026-12-07 13:00:06.000] CH2K8 sparse shared memory allocation: 6291456 bytes\n')
    result = summarize_run(tmp_path, 3, 6)
    assert result['sparse_allocation_mib'] == 1
    assert result['d3d12_sparse_heap_allocations'] == {
        'count': 3, 'bytes_allocated': 14680064, 'bytes_allocated_before_window': 4194304,
        'allocations_in_window': 1,
    }


def test_vertex_upload_comparison_uses_complete_phases_and_normalizes_sampled_bytes(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'started': '2026-12-07T13:00:00-05:00', 'vertex_upload_copy': 'compare',
    }))
    (tmp_path/'runtime.log').write_text(
        '[2026-12-07 13:00:01.000] CH2K8 vertex upload phase start: phase=0 frame=60 mode=baseline\n'
        '[2026-12-07 13:00:03.000] CH2K8 vertex upload phase end: phase=0 frame=180 copies=200 '
        'bytes=20000 samples=10 sampled_ns=10000 sampled_bytes=1000\n'
        '[2026-12-07 13:00:04.000] CH2K8 vertex upload phase start: phase=1 frame=240 mode=stream\n'
        '[2026-12-07 13:00:06.000] CH2K8 vertex upload phase end: phase=1 frame=360 copies=200 '
        'bytes=20000 samples=10 sampled_ns=9000 sampled_bytes=1800\n'
        '[2026-12-07 13:00:07.000] CH2K8 vertex upload phase start: phase=2 frame=420 mode=baseline\n')
    result = summarize_run(tmp_path, 1, 8)['vertex_upload_comparison']
    assert [phase['phase'] for phase in result['phases']] == [0, 1]
    assert result['modes']['baseline']['estimated_copy_ms_per_frame'] == pytest.approx(0.2 / 120)
    assert result['modes']['stream']['estimated_copy_ms_per_frame'] == pytest.approx(0.1 / 120)
    trimmed = summarize_run(tmp_path, 2, 8)['vertex_upload_comparison']
    assert set(trimmed['modes']) == {'stream'}


def test_native_gamma_resolve_flag_requires_d3d12_rtv(tmp_path):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Requires Windows PowerShell')
    (tmp_path/'default.xex').touch()
    exe = tmp_path/'unused.exe'
    exe.touch()
    command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
               str(ROOT/'tools/benchmark_gpu_path.ps1'), '-ValidateOnly',
               '-GameData', str(tmp_path), '-Executable', str(exe), '-NativeGammaResolve']
    rtv = subprocess.run([*command, '-Profile', 'd3d12-rtv-extent'],
                         check=True, capture_output=True, text=True)
    config = json.loads(rtv.stdout)
    assert config['native_gamma_resolve']
    assert '--ch2k8_native_gamma_resolve' in config['arguments']
    rov = subprocess.run([*command, '-Profile', 'd3d12-rov'], capture_output=True, text=True)
    assert rov.returncode != 0
    assert 'requires the D3D12 RTV profile' in rov.stderr


def test_gamma_resolve_comparison_uses_held_readbacks_away_from_phase_edges(tmp_path):
    header = bytearray(54)
    header[:2] = b'BM'
    struct.pack_into('<I', header, 10, 54)
    struct.pack_into('<ii', header, 18, 1, -1)
    struct.pack_into('<H', header, 28, 32)
    log = [
        '[2026-12-07 12:00:00.000] CH2K8 gamma resolve phase: frame=0 mode=stock',
        '[2026-12-07 12:00:01.000] CH2K8_BOOT_DEMO_TIPOFF held phase=6 elapsed=2.0 ticks=121',
        '[2026-12-07 12:00:02.000] CH2K8 native output capture: D:/game/output-0.bmp success=true',
        '[2026-12-07 12:00:02.900] CH2K8 native output capture: D:/game/output-1.bmp success=true',
        '[2026-12-07 12:00:03.000] CH2K8 gamma resolve phase: frame=120 mode=direct',
        '[2026-12-07 12:00:04.000] CH2K8 native output capture: D:/game/output-2.bmp success=true',
        '[2026-12-07 12:00:05.000] CH2K8 native output capture: D:/game/output-3.bmp success=true',
    ]
    for slot, red in enumerate((3, 8, 3, 4)):
        (tmp_path/f'output-{slot}.bmp').write_bytes(header + bytes([1, 2, red, slot]))

    comparison = compare_gamma_resolve_frames(tmp_path, '\n'.join(log))
    assert [item['file'] for item in comparison['readbacks']] == [
        'output-0.bmp', 'output-2.bmp', 'output-3.bmp']
    assert [(pair['reference_mode'], pair['mode'], pair['changed_rgb_pixels'],
             pair['max_channel_delta']) for pair in comparison['comparisons']] == [
        ('stock', 'direct', 0, 0), ('stock', 'direct', 1, 1), ('direct', 'direct', 1, 1)]


@pytest.mark.parametrize('mode, reuse, verify', [
    ('baseline', '--no-ch2k8_repeat_render_targets', '--no-ch2k8_verify_render_targets'),
    ('reuse', '--ch2k8_repeat_render_targets', '--no-ch2k8_verify_render_targets'),
    ('verify', '--no-ch2k8_repeat_render_targets', '--ch2k8_verify_render_targets'),
])
def test_render_target_reuse_requires_rtv_and_selects_one_mode(tmp_path, mode, reuse, verify):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Requires Windows PowerShell')
    (tmp_path/'default.xex').touch()
    exe = tmp_path/'unused.exe'
    exe.touch()
    command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
               str(ROOT/'tools/benchmark_gpu_path.ps1'), '-ValidateOnly',
               '-GameData', str(tmp_path), '-Executable', str(exe), '-RenderTargetReuse', mode]
    result = subprocess.run([*command, '-Profile', 'd3d12-rtv-extent',
                             '-RenderTargetTransfers', 'skip'],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    config = json.loads(result.stdout)
    assert config['render_target_reuse'] == mode
    assert config['render_target_transfers'] == 'skip'
    assert {'--ch2k8_render_target_stats', '--ch2k8_skip_empty_render_target_transfers',
            reuse, verify} <= set(config['arguments'])
    result = subprocess.run([*command, '-Profile', 'd3d12-rov'], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'require the D3D12 RTV profile.' in result.stderr


def test_render_target_summary_uses_deltas_between_in_window_samples(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({'started': '2026-11-27T18:00:00-05:00'}))
    (tmp_path/'runtime.log').write_text(
        '[2026-11-27 18:00:01.000] CH2K8 RTV update: updates=30 eligible=20 repeated=12 samples=1 sampled_ns=90\n'
        '[2026-11-27 18:00:03.000] CH2K8 RTV update: updates=60 eligible=48 repeated=35 samples=2 sampled_ns=190\n'
        '[2026-11-27 18:00:04.000] CH2K8 RTV update: updates=90 eligible=75 repeated=60 samples=3 sampled_ns=310\n'
        '[2026-11-27 18:00:06.000] CH2K8 RTV update: updates=120 eligible=105 repeated=81 samples=4 sampled_ns=500\n')
    result = summarize_run(tmp_path, 2, 5)['render_target_updates']
    assert result == {'bin_span_seconds': 1.0, 'updates': 30, 'eligible': 27,
                      'repeated': 25, 'samples': 1, 'sampled_mean_ns': 120,
                      'estimated_thread_ms_per_second': 0.0036}


def test_shared_invalidation_window_targets_only_d3d12(tmp_path):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Requires Windows PowerShell')
    (tmp_path/'default.xex').touch()
    exe = tmp_path/'unused.exe'
    exe.touch()
    command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
               str(ROOT/'tools/benchmark_gpu_path.ps1'), '-ValidateOnly',
               '-GameData', str(tmp_path), '-Executable', str(exe),
               '-SharedInvalidationPages', '16']
    result = subprocess.run([*command, '-Profile', 'd3d12-rtv-extent'],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    config = json.loads(result.stdout)
    assert config['shared_invalidation_pages'] == 16
    assert '--ch2k8_shared_invalidation_pages=16' in config['arguments']
    result = subprocess.run([*command, '-Profile', 'vulkan-fsi'], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'SharedInvalidationPages requires D3D12.' in result.stderr


@pytest.mark.parametrize('mode,flag', [
    ('coalesced', '--ch2k8_coalesce_reused_uploads'),
    ('index', '--ch2k8_index_upload_reuse'),
    ('index-compare', '--ch2k8_compare_index_upload_reuse'),
])
def test_upload_reuse_enables_the_snapshot_and_selected_policy(tmp_path, mode, flag):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Requires Windows PowerShell')
    (tmp_path/'default.xex').touch()
    executable = tmp_path/'unused.exe'
    executable.touch()
    result = subprocess.run([shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
        str(ROOT/'tools/benchmark_gpu_path.ps1'), '-ValidateOnly', '-GameData', str(tmp_path),
        '-Executable', str(executable), '-Profile', 'd3d12-rtv-extent', '-SharedUploadReuse', mode],
        capture_output=True, text=True, check=True)
    config = json.loads(result.stdout)
    assert config['shared_upload_reuse'] == mode
    assert '--ch2k8_reuse_shared_uploads' in config['arguments']
    assert flag in config['arguments']
    if mode == 'index-compare':
        assert '--ch2k8_index_upload_reuse' in config['arguments']
        assert config['capture_seconds'] == 85
        assert '--ch2k8_output_capture_count=10' in config['arguments']


def test_render_target_summary_reports_empty_transfer_passes_and_wrapper_time(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({'started': '2026-11-27T18:00:00-05:00'}))
    (tmp_path/'runtime.log').write_text(
        '[2026-11-27 18:00:03.000] CH2K8 RTV update: updates=60 eligible=0 repeated=0 samples=2 sampled_ns=190 '
        'total_sampled_ns=450 empty_transfer_passes_skipped=51\n'
        '[2026-11-27 18:00:04.000] CH2K8 RTV update: updates=90 eligible=0 repeated=0 samples=3 sampled_ns=310 '
        'total_sampled_ns=620 empty_transfer_passes_skipped=78\n')
    result = summarize_run(tmp_path, 2, 5)['render_target_updates']
    assert result['sampled_mean_ns'] == 120
    assert result['total_sampled_mean_ns'] == 170
    assert result['empty_transfer_passes_skipped'] == 27


def test_presentmon_summary_separates_displays_from_present_calls(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps(
        {'process_id': 42, 'presentmon_origin_qpc_ms': 10000}))
    (tmp_path/'presentmon.csv').write_text(
        'ProcessID,SwapChainAddress,CPUStartQPCTimeInMs,DisplayedTime,GPUBusy\n'
        '42,0x1,10000,8,99\n'
        '42,0x1,12000,16,2\n'
        '42,0x1,12500,NA,3\n'
        '42,0x1,13000,24,4\n'
        '42,0x2,12800,100,99\n'
        '21,0x1,12800,100,99\n')
    result = summarize_run(tmp_path, 1, 4)['presentmon']
    assert result == {
        'swap_chain': '0x1', 'span_seconds': 1, 'present_calls': 3,
        'displayed_samples': 2, 'gpu_busy_samples': 3,
        'displayed_presents_per_second': 50, 'displayed_duration_ms_p50': 20,
        'displayed_duration_ms_p95': 24, 'displayed_duration_ms_p99': 24,
        'gpu_busy_ms_per_second': 9,
    }


@pytest.mark.parametrize('mode,flag',[('baseline','--no-ch2k8_native_gpu_wait'),('optimized','--ch2k8_native_gpu_wait')])
def test_gpu_wait_and_process_affinity_controls_are_explicit(tmp_path,mode,flag):
    shell=shutil.which('powershell.exe')
    if not shell:pytest.skip('Requires Windows PowerShell')
    data=tmp_path/'disc';data.mkdir();(data/'default.xex').touch()
    executable=tmp_path/'unused.exe';executable.touch()
    result=subprocess.run([shell,'-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'tools/benchmark_gpu_path.ps1'),
        '-ValidateOnly','-GameData',str(data),'-Executable',str(executable),'-NativeGpuWait',mode,'-GpuWaitStats','-CpuAffinityMask','5'],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    config=json.loads(result.stdout)
    assert config['cpu_affinity_mask']=='0x5'
    assert flag in config['arguments'] and '--ch2k8_gpu_wait_stats' in config['arguments']
    assert not Path(config['run_root']).exists()


@pytest.mark.parametrize('pacing,flag',[('baseline','--no-ch2k8_native_present_pacing'),('optimized','--ch2k8_native_present_pacing')])
def test_visible_presentation_diagnostic_controls(tmp_path,pacing,flag):
    shell=shutil.which('powershell.exe')
    if not shell:pytest.skip('Requires Windows PowerShell')
    data=tmp_path/'disc';data.mkdir();(data/'default.xex').touch()
    executable=tmp_path/'unused.exe';executable.touch()
    result=subprocess.run([shell,'-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'tools/benchmark_gpu_path.ps1'),
        '-ValidateOnly','-GameData',str(data),'-Executable',str(executable),'-Visible','-PresentStats','-PresentPacing',pacing],
        capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    config=json.loads(result.stdout)
    assert config['visible_window'] is True
    assert flag in config['arguments'] and '--ch2k8_present_stats' in config['arguments']
    assert not Path(config['run_root']).exists()


@pytest.mark.parametrize('profile,backend,target,batching', [
    ('d3d12-rov', 'd3d12', '--render_target_path_d3d12=rov', False),
    ('d3d12-rov-batched', 'd3d12', '--render_target_path_d3d12=rov', True),
    ('d3d12-rtv', 'd3d12', '--render_target_path_d3d12=rtv', False),
    ('d3d12-rtv-extent', 'd3d12', '--render_target_path_d3d12=rtv', False),
    ('vulkan-fbo', 'vulkan', '--render_target_path_vulkan=fbo', False),
    ('vulkan-fsi', 'vulkan', '--render_target_path_vulkan=fsi', False),
    ('vulkan-fbo-batched', 'vulkan', '--render_target_path_vulkan=fbo', True),
    ('vulkan-fsi-batched', 'vulkan', '--render_target_path_vulkan=fsi', True),
])
def test_gpu_profiles_launch_the_requested_path_without_changing_coherence(tmp_path, profile, backend, target, batching):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Requires Windows PowerShell')
    data = tmp_path/'disc with spaces'
    data.mkdir()
    (data/'default.xex').write_bytes(b'')
    executable = tmp_path/'unused executable.exe'
    executable.write_bytes(b'')
    command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
               str(ROOT/'tools/benchmark_gpu_path.ps1'), '-ValidateOnly', '-Profile', profile,
               '-GameData', str(data), '-Executable', str(executable)]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    config = json.loads(result.stdout)
    args = config['arguments']
    assert f'--ch2k8_renderer={backend}' in args and target in args
    assert ('--ch2k8_video_memory_stats' in args) == (backend == 'd3d12')
    assert f'--game_data_root={data}' in args
    assert (f'--no-{backend}_submit_on_primary_buffer_end' in args) == batching
    assert ('--execute_unclipped_draw_vs_on_cpu' in args) == profile.endswith('-extent')
    assert not any('readback' in arg or 'occlusion' in arg for arg in args)
    assert '--ch2k8_output_capture_count=2' in args
    assert '--ch2k8_fixed_boot_demo' in args
    assert config['requested_boot_demo_matchup'] == 'duke_vs_north_carolina'
    assert config['boot_demo_matchup_verified'] is False
    assert config['isolated_user_data'] is True
    user_data_arg = next(arg for arg in args if arg.startswith('--user_data_root='))
    assert Path(user_data_arg.split('=', 1)[1]) == Path(config['run_root']) / 'userdata'
    assert config['capture_seconds'] == 55 and not config['matched_scene']
    assert config['boot_demo_tipoff_verified'] is False
    assert config['visible_window'] is False
    assert not Path(config['run_root']).exists()
    (data/'default.xex').unlink()
    failure = subprocess.run(command, capture_output=True, text=True)
    assert failure.returncode != 0 and 'default.xex' in failure.stderr


@pytest.mark.parametrize('effective,verified', [('0x5', True), ('0xffff', False), ('', False)])
def test_gpu_summary_verifies_effective_affinity(tmp_path, effective, verified):
    (tmp_path/'run.json').write_text(json.dumps({'cpu_affinity_mask':'0x5'}))
    (tmp_path/'process.csv').write_text(
        'elapsed_s,cpu_time_s,working_set_bytes,threads,cpu_affinity_mask\n'
        f'120,200,1024,10,{effective}\n130,210,1024,10,{effective}\n')
    assert summarize_run(tmp_path)['cpu_affinity_verified'] is verified


def test_gpu_summary_keeps_unsupported_sensors_and_timing_limits(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({'profile': 'vulkan-fbo', 'executable_sha256': 'abc'}))
    (tmp_path/'guest-frames.csv').write_text(
        'elapsed_ms,submit_interval_ms,swap_wall_ms,swap_thread_cpu_ms\n'
        '1000,16,1,0\n120000,50,0.002,0\n121000,60,0.003,0\n')
    (tmp_path/'process.csv').write_text(
        'elapsed_s,cpu_time_s,working_set_bytes,threads,private_bytes\n'
        '120,200,1024,10,4096\n130,230,2048,11,8192\n')
    (tmp_path/'amd.csv').write_text('second,gfx_clock_raw,gfx_activity_raw,throttler_raw\n'
                                 '10,200,20,0\n120,2600,80,NA\n130,2700,90,NA\n')
    (tmp_path/'runtime.log').write_text('Creating graphics pipeline state\n'
                                      'Skipping Vulkan frame presentation\n')
    result = summarize_run(tmp_path)
    assert result['guest_submissions']['submissions'] == 2
    assert result['mean_process_cpu_cores'] == 3
    assert result['peak_sampled_working_set_bytes'] == 2048
    assert result['median_sampled_working_set_bytes'] == 1536
    assert result['median_sampled_private_bytes'] == 6144
    assert result['amd_raw_sensor_medians']['gfx_clock_raw'] == 2650
    assert result['amd_raw_sensor_medians']['throttler_raw'] is None
    assert result['pipeline_creation_log_entries'] == 1
    assert result['placeholder_presentation_skip_entries'] == 1
    assert not result['matched_scene']
    assert 'can differ from unique game frames' in result['limits']


def test_gpu_constant_bins_use_log_timestamps_and_weight_packet_work(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({'started':'2026-11-01T10:00:00-05:00'}))
    (tmp_path/'guest-frames.csv').write_text(
        'elapsed_ms,submit_interval_ms,swap_wall_ms,swap_thread_cpu_ms\n'
        '120000,16,0.002,0\n121000,16,0.002,0\n')
    (tmp_path/'runtime.log').write_text(
        '[2026-11-01 10:00:01.000] CH2K8_GPU_CONSTANTS native=true single=999 ranges=0 words=999 skipped=999 skipped_words=999 float_uploads=999 system_uploads=999 bool_uploads=0\n'
        '[2026-11-01 10:02:10.000] CH2K8_GPU_CONSTANTS native=true single=10 ranges=2 words=100 skipped=6 skipped_words=50 float_uploads=4 system_uploads=2 bool_uploads=1 fast_words=40 slow_words=60 fast_ns=80 slow_ns=360 fast_packets=2 slow_packets=3\n'
        '[2026-11-01 10:00:01.000] CH2K8 shared uploads: 100000 bytes in 6 copies\n'
        '[2026-11-01 10:02:11.000] CH2K8 shared uploads: 8192 bytes in 2 copies\n')
    report = summarize_run(tmp_path)
    assert report['shared_upload_bins'] == {
        'samples': 1, 'median_bytes': 8192, 'median_copies': 2,
        'bytes_per_guest_submission': 4096,
    }
    totals = report['shader_constant_bins']['true']
    assert totals['bins'] == 1 and totals['skipped_request_fraction'] == 0.5
    assert totals['fast_ns_per_word'] == 2 and totals['slow_ns_per_word'] == 6
    assert totals['float_uploads'] == 4


def test_gpu_summary_reports_same_run_transfer_comparison(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'started': '2026-11-01T10:00:00-05:00', 'boot_demo_matchup_verified': True,
        'boot_demo_team_indices': [11, 16],
    }))
    (tmp_path/'runtime.log').write_text(
        '[2026-11-01 10:00:01.000] CH2K8 empty RTV transfer A/B: reference_samples=1 reference_ns=8 bypass_samples=1 bypass_ns=4\n'
        '[2026-11-01 10:02:10.000] CH2K8 empty RTV transfer A/B: reference_samples=30 reference_ns=240 bypass_samples=20 bypass_ns=80\n'
        '[2026-11-01 10:02:20.000] CH2K8 empty RTV transfer A/B: reference_samples=50 reference_ns=440 bypass_samples=30 bypass_ns=110\n')
    report = summarize_run(tmp_path)
    assert report['boot_demo_matchup_verified'] and report['boot_demo_team_indices'] == [11, 16]
    assert report['empty_render_target_transfer_comparison'] == {
        'reference_samples': 20, 'reference_mean_ns': 10,
        'bypass_samples': 10, 'bypass_mean_ns': 3,
    }


def test_gpu_summary_defaults_to_the_verified_tipoff_window(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'stable_window_seconds': [22, 42], 'boot_demo_tipoff_verified': True,
    }))
    (tmp_path/'guest-frames.csv').write_text(
        'elapsed_ms,submit_interval_ms,swap_wall_ms,swap_thread_cpu_ms\n'
        '21000,40,0.002,0\n22000,16,0.002,0\n41000,16,0.002,0\n42000,40,0.002,0\n')
    report = summarize_run(tmp_path)
    assert report['window_seconds'] == [22, 42]
    assert report['boot_demo_tipoff_verified']
    assert report['guest_submissions']['submissions'] == 2
    cli = subprocess.run([sys.executable, str(ROOT/'tools/summarize_gpu_run.py'), str(tmp_path)],
                         check=True, capture_output=True, text=True)
    assert json.loads(cli.stdout)['window_seconds'] == [22, 42]


def test_tipoff_reference_requires_pixel_identical_readbacks_in_both_runs(tmp_path):
    reference = tmp_path/'reference'
    candidate = tmp_path/'candidate'
    metadata = {'boot_demo_matchup_verified': True, 'boot_demo_tipoff_verified': True,
                'boot_demo_team_indices': [11, 16]}
    header = bytearray(54)
    header[:2] = b'BM'
    struct.pack_into('<I', header, 10, 54)
    struct.pack_into('<ii', header, 18, 1, -1)
    struct.pack_into('<H', header, 28, 32)
    for run in (reference, candidate):
        run.mkdir()
        (run/'run.json').write_text(json.dumps(metadata))
        for index in range(2):
            (run/f'output-{index}.bmp').write_bytes(header + bytes([1, 2, 3, index]))

    report = summarize_run(candidate, reference_run=reference)
    assert report['matched_scene']
    assert report['tipoff_readback_comparison']['different_player_positions'] is None
    positions = ''.join(f'CH2K8_BOOT_DEMO_POSITION side={side} role={role} '
                        'xyz=3f800000/00000000/00000000\n'
                        for side in range(2) for role in range(1, 6))
    for run in (reference, candidate):
        (run/'runtime.log').write_text(positions)
    assert summarize_run(candidate, reference_run=reference)['matched_scene']
    (candidate/'runtime.log').write_text(positions.replace(
        'side=1 role=5 xyz=3f800000', 'side=1 role=5 xyz=3f800001'))
    report = summarize_run(candidate, reference_run=reference)
    assert not report['matched_scene']
    assert report['tipoff_readback_comparison']['different_player_positions'] == ['1/5']
    (candidate/'runtime.log').write_text(positions)
    (reference/'output-1.bmp').write_bytes(header + bytes([1, 2, 4, 0]))
    report = summarize_run(candidate, reference_run=reference)
    assert not report['matched_scene']
    assert report['tipoff_readback_comparison']['reference_checks'] == [
        {'file': 'output-1.bmp', 'changed_rgb_pixels': 1}]
    cli = subprocess.run([sys.executable, str(ROOT/'tools/summarize_gpu_run.py'), str(candidate),
                          '--reference-run', str(reference)], capture_output=True, text=True)
    assert cli.returncode == 1
    assert not json.loads(cli.stdout)['matched_scene']

    (candidate/'output-1.bmp').unlink()
    with pytest.raises(ValueError, match='at least two'):
        summarize_run(candidate, reference_run=reference)


def test_gpu_summary_reports_whole_run_peak_and_steady_video_memory(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'started': '2026-11-01T10:00:00-05:00', 'stable_window_seconds': [20, 30],
    }))
    (tmp_path/'runtime.log').write_text(
        '[2026-11-01 10:00:10.000] CH2K8_GPU_MEMORY local_bytes=900 local_budget_bytes=1000 nonlocal_bytes=50 nonlocal_budget_bytes=9000\n'
        '[2026-11-01 10:00:20.000] CH2K8_GPU_MEMORY local_bytes=400 local_budget_bytes=1000 nonlocal_bytes=75 nonlocal_budget_bytes=9000\n'
        '[2026-11-01 10:00:22.000] CH2K8_GPU_MEMORY local_bytes=600 local_budget_bytes=800 nonlocal_bytes=100 nonlocal_budget_bytes=8000\n')
    memory = summarize_run(tmp_path)['d3d12_video_memory']
    assert memory['run_samples'] == 3 and memory['window_samples'] == 2
    assert memory['local'] == {'run_peak_usage_bytes': 900, 'window_median_usage_bytes': 500,
                               'window_peak_usage_bytes': 600, 'window_min_budget_bytes': 800}
    assert memory['nonlocal']['run_peak_usage_bytes'] == 100


def test_gpu_summary_attributes_window_uploads_and_snapshot_reuse(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'started': '2026-11-01T10:00:00-05:00', 'stable_window_seconds': [20, 30],
        'shared_upload_reuse': 'coalesced',
    }))
    (tmp_path/'runtime.log').write_text(
        '[2026-11-01 10:00:10.000] CH2K8 shared upload source: vertex bytes=500 copies=1 reused_bytes=100\n'
        '[2026-11-01 10:00:20.000] CH2K8 shared upload source: vertex bytes=200 copies=2 reused_bytes=50\n'
        '[2026-11-01 10:00:21.000] CH2K8 shared upload source: vertex bytes=300 copies=4 reused_bytes=0\n'
        '[2026-11-01 10:00:21.000] CH2K8 shared upload source: texture bytes=10 copies=1 reused_bytes=0\n')
    report = summarize_run(tmp_path)
    assert report['shared_upload_reuse'] == 'coalesced'
    assert report['shared_upload_sources'] == {
        'vertex': {'samples': 2, 'median_bytes': 250, 'median_copies': 3, 'median_reused_bytes': 25},
        'texture': {'samples': 1, 'median_bytes': 10, 'median_copies': 1, 'median_reused_bytes': 0},
    }


def test_index_comparison_requires_a_complete_phase_in_the_measurement_window(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({
        'started': '2026-11-01T10:00:00-05:00', 'stable_window_seconds': [20, 40],
    }))
    header = bytearray(54)
    header[:2] = b'BM'
    struct.pack_into('<I', header, 10, 54)
    struct.pack_into('<IiiHHI', header, 14, 40, 1, -1, 1, 32, 0)
    for slot in (0, 1):
        (tmp_path/f'output-{slot}.bmp').write_bytes(header + bytes([1, 0, 0, 255]))
    (tmp_path/'runtime.log').write_text(
        '[2026-11-01 10:00:19.000] CH2K8 index upload phase start: phase=1 frame=240 mode=index\n'
        '[2026-11-01 10:00:20.000] CH2K8 index upload phase end: phase=1 frame=360 requests=100 '
        'copies=20 bytes=20480 reused_bytes=81920 samples=8 sampled_ns=8000\n'
        '[2026-11-01 10:00:21.000] CH2K8 index upload phase start: phase=2 frame=420 mode=off\n'
        '[2026-11-01 10:00:22.000] CH2K8 native output capture: D:/test/output-0.bmp success=true\n'
        '[2026-11-01 10:00:23.000] CH2K8 index upload phase end: phase=2 frame=540 requests=120 '
        'copies=240 bytes=983040 reused_bytes=0 samples=10 sampled_ns=10000\n'
        '[2026-11-01 10:00:24.000] CH2K8 index upload phase start: phase=3 frame=600 mode=index\n'
        '[2026-11-01 10:00:25.000] CH2K8 native output capture: D:/test/output-1.bmp success=true\n'
        '[2026-11-01 10:00:26.000] CH2K8 index upload phase end: phase=3 frame=720 requests=120 '
        'copies=12 bytes=49152 reused_bytes=442368 samples=10 sampled_ns=5000\n'
        '[2026-11-01 10:00:39.000] CH2K8 index upload phase start: phase=4 frame=780 mode=off\n')
    result = summarize_run(tmp_path)['index_upload_comparison']
    assert [phase['phase'] for phase in result['phases']] == [2, 3]
    assert result['modes']['off']['index_copies_per_frame'] == 2
    assert result['modes']['index']['estimated_upload_cpu_ms_per_frame'] == .0005
    assert result['identical_cross_mode_readback_hashes'] == 1


def test_black_frame_detection_ignores_alpha_and_rejects_truncated_data(tmp_path):
    header = bytearray(54)
    header[:2] = b'BM'
    struct.pack_into('<I', header, 10, 54)
    struct.pack_into('<IiiHHI', header, 14, 40, 2, -1, 1, 32, 0)
    path = tmp_path/'output.bmp'
    path.write_bytes(header+bytes([0,0,0,255,0,0,0,255]))
    assert inspect_native_readback(path)['all_black']
    path.write_bytes(header+bytes([0,0,0,255,0,0,1,0]))
    assert inspect_native_readback(path)['non_black_pixel_fraction'] == 0.5
    path.write_bytes(header+b'\x00')
    assert 'Truncated' in inspect_native_readback(path)['error']
