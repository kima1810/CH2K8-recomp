"""Report backend experiments without treating guest submissions as display FPS."""
import argparse
import csv
import hashlib
import json
import math
import statistics
import re
import struct
from datetime import datetime
from pathlib import Path

from summarize_guest_frames import summarize


def read_csv(path):
    if not path.is_file():
        return []
    with path.open(encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def summarize_presentmon(path, pid, origin_ms, start, end):
    chains = {}
    for row in read_csv(path):
        if row.get('ProcessID') != str(pid):
            continue
        qpc = row.get('CPUStartQPCTimeInMs') or row.get('CPUStartQPCTime')
        if not qpc or qpc == 'NA':
            continue
        elapsed = (float(qpc) - origin_ms) / 1000
        if start <= elapsed < end:
            chains.setdefault(row['SwapChainAddress'], []).append((elapsed, row))
    if not chains:
        return None

    def displayed(row):
        return row.get('DisplayedTime') not in (None, '', 'NA')

    # The principal swap chain is the one with the most displayed presentations.
    # Fall back to row count if the display provider was unavailable.
    chain = max(chains, key=lambda key: (
        sum(displayed(row) for _, row in chains[key]), len(chains[key])))
    traces = chains[chain]
    span = max(t for t, _ in traces) - min(t for t, _ in traces)
    durations = sorted(float(row['DisplayedTime']) for _, row in traces
                       if displayed(row) and float(row['DisplayedTime']) > 0)
    gpu_busy = [float(row['GPUBusy']) for _, row in traces
                if row.get('GPUBusy') not in (None, '', 'NA')]
    result = {'swap_chain': chain, 'span_seconds': span, 'present_calls': len(traces),
              'displayed_samples': len(durations), 'gpu_busy_samples': len(gpu_busy)}
    if durations:
        result['displayed_presents_per_second'] = 1000 * len(durations) / sum(durations)
        result['displayed_duration_ms_p50'] = statistics.median(durations)
        result['displayed_duration_ms_p95'] = durations[math.ceil(0.95 * len(durations)) - 1]
        result['displayed_duration_ms_p99'] = durations[math.ceil(0.99 * len(durations)) - 1]
    if gpu_busy and span > 0:
        result['gpu_busy_ms_per_second'] = sum(gpu_busy) / span
    return result


def read_native_readback(path):
    """Read the visible pixels of a top-down BGRA native capture."""
    data = path.read_bytes()
    if len(data) < 54 or data[:2] != b'BM':
        raise ValueError('Invalid BMP header')
    offset = struct.unpack_from('<I', data, 10)[0]
    width, height = struct.unpack_from('<ii', data, 18)
    bits = struct.unpack_from('<H', data, 28)[0]
    compression = struct.unpack_from('<I', data, 30)[0]
    if not (0 < width <= 8192 and -8192 <= height < 0 and bits == 32 and compression == 0):
        raise ValueError('Unsupported native readback layout')
    pixels = width * -height
    if offset < 54 or offset+pixels*4 > len(data):
        raise ValueError('Truncated native readback')
    return width, -height, data[offset:offset+pixels*4]


def inspect_native_readback(path):
    try:
        width, height, bgra = read_native_readback(path)
    except ValueError as error:
        return {'file': path.name, 'error': str(error)}
    pixels = width * height
    count = sum(bool(bgra[i] or bgra[i+1] or bgra[i+2]) for i in range(0, len(bgra), 4))
    return {'file': path.name, 'width': width, 'height': height,
            'all_black': count == 0, 'non_black_pixel_fraction': count/pixels}


def read_runtime_log(root):
    path = root/'runtime.log'
    return path.read_text(encoding='utf-8-sig', errors='replace') if path.is_file() else ''


def tipoff_player_positions(log):
    rows = re.findall(r'\bCH2K8_BOOT_DEMO_POSITION side=([01]) role=([1-5]) '
                      r'xyz=([0-9a-f]{8}/[0-9a-f]{8}/[0-9a-f]{8})\s*$', log, flags=re.M)
    if len(rows) != 10:
        return None
    positions = {f'{side}/{role}': xyz for side, role, xyz in sorted(rows)}
    return positions if len(positions) == 10 else None


def compare_gamma_resolve_frames(root, log):
    """Compare adjacent same-boot readbacks away from a resolve mode transition."""
    records = re.finditer(r'^\[([^]]+)\].*?CH2K8(?:'
                          r'_BOOT_DEMO_TIPOFF held phase=6\b|'
                          r' gamma resolve phase: frame=\d+ mode=(stock|direct)\s*$|'
                          r' native output capture: .*[/\\](output-\d+\.bmp) success=true\s*$)',
                          log, flags=re.M)
    phase_time = None
    mode = None
    held = False
    pending = []
    accepted = []
    margin = 0.25
    for record in records:
        now = datetime.fromisoformat(record[1])
        if record[2]:
            accepted.extend(item for item in pending if (now - item[0]).total_seconds() > margin)
            pending.clear()
            phase_time, mode = now, record[2]
        elif record[3]:
            if held and phase_time and (now - phase_time).total_seconds() > margin:
                pending.append((now, mode, record[3]))
        else:
            held = True
    accepted.extend(pending)

    previous = {}
    comparisons = []
    readbacks = []
    for _, mode, name in accepted:
        try:
            width, height, actual = read_native_readback(root/name)
        except (OSError, ValueError):
            continue
        if not (any(actual[0::4]) or any(actual[1::4]) or any(actual[2::4])):
            continue
        readbacks.append({'file': name, 'mode': mode})
        for other_mode, (other_name, size, expected) in previous.items():
            if size != (width, height):
                continue
            changed = 0
            peak = 0
            for i in range(0, len(actual), 4):
                if actual[i:i+3] != expected[i:i+3]:
                    changed += 1
                    peak = max(peak, *(abs(actual[i+j] - expected[i+j]) for j in range(3)))
            comparisons.append({'reference': other_name, 'readback': name,
                                'reference_mode': other_mode, 'mode': mode,
                                'changed_rgb_pixels': changed, 'max_channel_delta': peak})
        previous[mode] = name, (width, height), actual
    return {'readbacks': readbacks, 'comparisons': comparisons}


def compare_tipoff_readbacks(root, metadata, reference, positions):
    """Require both launches to reproduce one held-tipoff image across their readbacks."""
    if root.resolve() == reference.resolve():
        raise ValueError('The reference must be a separate benchmark run')
    reference_metadata = json.loads((reference/'run.json').read_text(encoding='utf-8-sig'))
    for run in (metadata, reference_metadata):
        if (not run.get('boot_demo_tipoff_verified') or not run.get('boot_demo_matchup_verified')
                or run.get('boot_demo_team_indices') != [11, 16]):
            raise ValueError('Both runs must have a verified Duke and North Carolina held tipoff')
    reference_paths = sorted(reference.glob('output-*.bmp'))
    run_paths = sorted(root.glob('output-*.bmp'))
    if len(reference_paths) < 2 or len(run_paths) < 2:
        raise ValueError('Both runs must have at least two held-tipoff readbacks')

    def visible_bgra(path):
        width, height, bgra = read_native_readback(path)
        if not (any(bgra[0::4]) or any(bgra[1::4]) or any(bgra[2::4])):
            raise ValueError(f'Black tipoff readback: {path}')
        return width, height, bgra

    width, height, expected = visible_bgra(reference_paths[0])
    reference_positions = tipoff_player_positions(read_runtime_log(reference))
    comparison = {'reference_run': str(reference.resolve()), 'reference_readback': reference_paths[0].name,
                  'width': width, 'height': height, 'reference_checks': [], 'run_checks': [],
                  'different_player_positions': None}
    if positions is not None and reference_positions is not None:
        comparison['different_player_positions'] = [
            key for key in positions if positions[key] != reference_positions[key]]
    for paths, key in ((reference_paths[1:], 'reference_checks'), (run_paths, 'run_checks')):
        for path in paths:
            actual_width, actual_height, actual = visible_bgra(path)
            if (actual_width, actual_height) != (width, height):
                raise ValueError(f'Tipoff readback dimensions differ: {path}')
            changed = sum(expected[i:i+3] != actual[i:i+3] for i in range(0, len(expected), 4))
            comparison[key].append({'file': path.name, 'changed_rgb_pixels': changed})
    return comparison


def summarize_index_upload_comparison(root, frames, phases, captures):
    result = {'phases': phases, 'modes': {}, 'readbacks': []}
    for phase in phases:
        if frames.is_file():
            guest = summarize(frames, *phase['window_seconds'])
            phase['guest_interval_p99_ms'] = guest['metrics_ms'].get('submit_interval_ms', {}).get('p99')
        begin, end = phase['window_seconds']
        for elapsed, name in captures:
            # Allow for the asynchronous presenter readback and the log timestamp.
            if begin + 0.2 <= elapsed < end - 0.2:
                path = root / name
                if path.is_file() and inspect_native_readback(path).get('all_black') is False:
                    result['readbacks'].append({'file': name, 'mode': phase['mode'],
                                                'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    for mode in ('off', 'index'):
        group = [phase for phase in phases if phase['mode'] == mode]
        if not group:
            continue
        totals = {key: sum(phase[key] for phase in group) for key in
                  ('frames', 'requests', 'copies', 'bytes', 'reused_bytes', 'samples', 'sampled_ns')}
        intervals = [phase['guest_interval_p99_ms'] for phase in group
                     if phase.get('guest_interval_p99_ms') is not None]
        totals['index_copies_per_frame'] = totals['copies'] / totals['frames']
        totals['index_bytes_per_frame'] = totals['bytes'] / totals['frames']
        totals['estimated_upload_cpu_ms_per_frame'] = sum(
            phase['sampled_ns'] / phase['samples'] * phase['requests'] for phase in group
        ) / totals['frames'] / 1e6
        totals['median_phase_guest_interval_p99_ms'] = statistics.median(intervals) if intervals else None
        result['modes'][mode] = totals
    reference_hashes = {item['sha256'] for item in result['readbacks'] if item['mode'] == 'off'}
    result['identical_cross_mode_readback_hashes'] = len(reference_hashes & {
        item['sha256'] for item in result['readbacks'] if item['mode'] == 'index'})
    return result


def summarize_vertex_upload_comparison(log, frames, begun, start, end):
    records = re.finditer(
        r'^\[([^]]+)\].*?CH2K8 vertex upload phase (start|end): phase=(\d+) frame=(\d+) (.*)$',
        log, flags=re.M)
    starts = {}
    phases = []
    for timestamp, event, phase, frame, fields in (record.groups() for record in records):
        elapsed = (datetime.fromisoformat(timestamp).replace(tzinfo=begun.tzinfo) - begun).total_seconds()
        values = dict(field.split('=', 1) for field in fields.split())
        if event == 'start':
            starts[phase] = elapsed, int(frame), values['mode']
        elif phase in starts:
            begin, first_frame, mode = starts.pop(phase)
            if (start <= begin < elapsed <= end and int(frame) > first_frame
                    and int(values.get('sampled_bytes', '0'))):
                phases.append({'phase': int(phase), 'mode': mode, 'frames': int(frame) - first_frame,
                               'window_seconds': [begin, elapsed],
                               **{key: int(value) for key, value in values.items()}})

    modes = {}
    for mode in ('baseline', 'stream'):
        group = [phase for phase in phases if phase['mode'] == mode]
        if not group:
            continue
        totals = {key: sum(phase[key] for phase in group) for key in
                  ('frames', 'copies', 'bytes', 'samples', 'sampled_bytes', 'sampled_ns')}
        totals['copies_per_frame'] = totals['copies'] / totals['frames']
        totals['bytes_per_frame'] = totals['bytes'] / totals['frames']
        totals['estimated_copy_ms_per_frame'] = sum(
            phase['sampled_ns'] * phase['bytes'] / phase['sampled_bytes'] for phase in group
        ) / totals['frames'] / 1e6
        if frames.is_file():
            guest_p99 = [summarize(frames, *phase['window_seconds'])['metrics_ms']
                         .get('submit_interval_ms', {}).get('p99') for phase in group]
            guest_p99 = [p99 for p99 in guest_p99 if p99 is not None]
            totals['median_phase_guest_interval_p99_ms'] = statistics.median(guest_p99) if guest_p99 else None
        modes[mode] = totals
    return {'phases': phases, 'modes': modes}


def summarize_page_refresh_comparison(log, frames, begun, start, end, memory_samples):
    records = re.finditer(
        r'^\[([^]]+)\].*?CH2K8 page refresh phase (start|end): phase=(\d+) frame=(\d+) '
        r'(?:mode=(refresh|retain)|bytes=(\d+) copies=(\d+) vertex_bytes=(\d+) vertex_copies=(\d+) '
        r'cpu_ticks=(\d+) cpu_sample_valid=(true|false))$', log, flags=re.M)
    starts = {}
    phases = []
    for record in records:
        elapsed = (datetime.fromisoformat(record[1]).replace(tzinfo=begun.tzinfo) - begun).total_seconds()
        phase, frame = int(record[3]), int(record[4])
        if record[2] == 'start':
            starts[phase] = elapsed, frame, record[5]
        elif phase in starts:
            begin, first_frame, mode = starts.pop(phase)
            if start <= begin < elapsed <= end and frame > first_frame:
                completed = {'phase': phase, 'mode': mode, 'frames': frame - first_frame,
                             'window_seconds': [begin, elapsed], 'bytes': int(record[6]),
                             'copies': int(record[7]), 'vertex_bytes': int(record[8]),
                             'vertex_copies': int(record[9]),
                             'cpu_ticks': int(record[10]) if record[11] == 'true' else None}
                if frames.is_file():
                    guest = summarize(frames, begin, elapsed)['metrics_ms'].get('submit_interval_ms', {})
                    completed['guest_p99_ms'] = guest.get('p99')
                phases.append(completed)
    modes = {}
    for mode in ('refresh', 'retain'):
        group = [phase for phase in phases if phase['mode'] == mode]
        if not group:
            continue
        totals = {key: sum(phase[key] for phase in group)
                  for key in ('frames', 'bytes', 'copies', 'vertex_bytes', 'vertex_copies')}
        for key in ('bytes', 'copies', 'vertex_bytes', 'vertex_copies'):
            totals[key + '_per_frame'] = totals[key] / totals['frames']
        timed = [phase for phase in group if phase['cpu_ticks'] is not None]
        totals['cpu_sampled_frames'] = sum(phase['frames'] for phase in timed)
        totals['graphics_cpu_ms_per_frame'] = (
            sum(phase['cpu_ticks'] for phase in timed) * 0.0001 / totals['cpu_sampled_frames']
            if timed else None)
        p99 = [phase['guest_p99_ms'] for phase in group if phase.get('guest_p99_ms') is not None]
        totals['median_phase_guest_p99_ms'] = statistics.median(p99) if p99 else None
        phase_windows = [phase['window_seconds'] for phase in group]
        phase_memory = [sample for elapsed, sample in memory_samples
                        if any(begin <= elapsed < finish for begin, finish in phase_windows)]
        if phase_memory:
            totals['d3d12_video_memory'] = {'samples': len(phase_memory)}
            for name, index in (('local', 0), ('nonlocal', 2)):
                usage = [sample[index] for sample in phase_memory]
                totals['d3d12_video_memory'][name] = {
                    'median_usage_bytes': statistics.median(usage),
                    'peak_usage_bytes': max(usage),
                }
        modes[mode] = totals
    return {'phases': phases, 'modes': modes}


def summarize_native_primitives(log, comparison):
    mode_names = {'refresh': 'reference', 'retain': 'native'}
    modes = {mode_names[key]: values for key, values in comparison['modes'].items()}
    phases = {phase['phase']: phase for phase in comparison['phases']}
    records = re.finditer(
        r'CH2K8 primitive phase: phase=(\d+) mode=(reference|native) samples=(\d+) '
        r'native=(\d+) mismatches=(\d+) ns=(\d+)$', log, flags=re.M)
    for record in records:
        phase = phases.get(int(record[1]))
        if not phase or mode_names[phase['mode']] != record[2]:
            continue
        keys = ('samples', 'native_samples', 'mismatches', 'ns')
        timing = modes[record[2]].setdefault('primitive_processing', dict.fromkeys(keys, 0))
        for key, value in zip(keys, record.groups()[2:]):
            timing[key] += int(value)
    for values in modes.values():
        timing = values.get('primitive_processing')
        if timing and timing['samples']:
            timing['mean_ns'] = timing['ns'] / timing['samples']
    return modes


def summarize_draw_reuse(log, comparison):
    names = {'refresh': 'reference', 'retain': 'reuse'}
    modes = {names[key]: values for key, values in comparison['modes'].items()}
    phases = {phase['phase']: names[phase['mode']] for phase in comparison['phases']}
    records = re.finditer(
        r'CH2K8 draw reuse phase: phase=(\d+) samples=(\d+) pipeline_ns=(\d+) '
        r'texture_ns=(\d+) binding_ns=(\d+) skipped_bindings=(\d+)$', log, flags=re.M)
    keys = ('draw_samples', 'pipeline_ns', 'texture_ns', 'binding_ns', 'skipped_bindings')
    for record in records:
        mode = phases.get(int(record[1]))
        if mode:
            totals = modes[mode].setdefault('draw_scopes', dict.fromkeys(keys, 0))
            for key, value in zip(keys, record.groups()[1:]):
                totals[key] += int(value)
    for mode in modes.values():
        totals = mode.get('draw_scopes')
        if totals and totals['draw_samples']:
            for key in ('pipeline_ns', 'texture_ns', 'binding_ns'):
                totals[f'mean_{key}'] = totals[key] / totals['draw_samples']
    return modes


def summarize_constant_buffers(log, comparison):
    modes = summarize_draw_reuse(log, comparison)
    names = {'refresh': 'reference', 'retain': 'reuse'}
    phases = {phase['phase']: names[phase['mode']] for phase in comparison['phases']}
    records = re.finditer(
        r'CH2K8 constant phase: phase=(\d+) bytes=(\d+) uploads=(\d+) '
        r'descriptors=(\d+) persistent=(\d+)$', log, flags=re.M)
    keys = ('constant_bytes', 'constant_uploads', 'descriptor_rebuilds', 'persistent_uploads')
    for record in records:
        mode = phases.get(int(record[1]))
        if mode:
            totals = modes[mode].setdefault('constant_buffers', dict.fromkeys(keys, 0))
            for key, value in zip(keys, record.groups()[1:]):
                totals[key] += int(value)
    for mode in modes.values():
        for key, total in mode.get('constant_buffers', {}).items():
            mode[key + '_per_frame'] = total / mode['frames']
    return modes


def summarize_native_commands(log, comparison):
    modes = {'reference' if mode == 'refresh' else 'native': values
             for mode, values in comparison['modes'].items()}
    phases = {phase['phase']: phase['mode'] for phase in comparison['phases']}
    records = re.finditer(
        r'CH2K8 native command phase: phase=(\d+) dma=(\d+) auto=(\d+) '
        r'(?:barriers=\d+ textures=\d+ )?targets=(\d+)$', log, flags=re.M)
    keys = ('dma_packets', 'auto_indexed_draws', 'bound_render_target_reuses')
    for record in records:
        phase = phases.get(int(record[1]))
        if phase:
            totals = modes['reference' if phase == 'refresh' else 'native'].setdefault(
                'native_commands', dict.fromkeys(keys, 0))
            for key, value in zip(keys, record.groups()[1:]):
                totals[key] += int(value)
    return modes


def summarize_run(root, start=None, end=None, reference_run=None):
    root = Path(root)
    metadata = json.loads((root/'run.json').read_text(encoding='utf-8-sig'))
    fixed_start, fixed_end = metadata.get('stable_window_seconds', [120, 180])
    start = fixed_start if start is None else start
    end = fixed_end if end is None else end
    if not 0 <= start < end:
        raise ValueError('Require 0 <= start < end')
    result = {'profile': metadata.get('profile'),
              'workload': metadata.get('workload'),
              'visible_window': metadata.get('visible_window'),
              'cpu_affinity_mask': metadata.get('cpu_affinity_mask'),
              'executable_sha256': metadata.get('executable_sha256'),
              'runtime_binaries_sha256': metadata.get('runtime_binaries_sha256'),
              'matched_scene': False, 'window_seconds': [start, end],
              'requested_boot_demo_matchup': metadata.get('requested_boot_demo_matchup'),
              'boot_demo_matchup_verified': metadata.get('boot_demo_matchup_verified', False),
              'boot_demo_tipoff_verified': metadata.get('boot_demo_tipoff_verified', False),
              'boot_demo_tipoff_seconds': metadata.get('boot_demo_tipoff_seconds'),
              'boot_demo_team_indices': metadata.get('boot_demo_team_indices'),
              'stopped_at_limit': metadata.get('stopped_at_limit'),
              'render_target_reuse': metadata.get('render_target_reuse'),
              'render_target_transfers': metadata.get('render_target_transfers'),
              'native_gamma_resolve': metadata.get('native_gamma_resolve', False),
              'native_draw_recording': metadata.get('native_draw_recording'),
              'memexport_residency': metadata.get('memexport_residency'),
              'vertex_residency': metadata.get('vertex_residency'),
              'native_primitives': metadata.get('native_primitives'),
              'draw_reuse': metadata.get('draw_reuse'),
              'constant_buffers': metadata.get('constant_buffers'),
              'native_command_path': metadata.get('native_command_path'),
              'rtv_texture_signs': metadata.get('rtv_texture_signs'),
              'shared_invalidation_pages': metadata.get('shared_invalidation_pages'),
              'sparse_allocation_mib': metadata.get('sparse_allocation_mib'),
              'shared_upload_trim': metadata.get('shared_upload_trim'),
              'shared_upload_reuse': metadata.get('shared_upload_reuse'),
              'exit_code': metadata.get('exit_code')}
    frames = root/'guest-frames.csv'
    result['guest_submissions'] = summarize(frames, start, end) if frames.is_file() else None
    origin_ms = metadata.get('presentmon_origin_qpc_ms')
    if origin_ms is not None:
        result['presentmon'] = summarize_presentmon(
            root/'presentmon.csv', metadata.get('process_id'), origin_ms, start, end)
    process = [r for r in read_csv(root/'process.csv') if start <= float(r['elapsed_s']) < end]
    masks = sorted({r.get('cpu_affinity_mask', '') for r in process})
    result['observed_cpu_affinity_masks'] = masks
    requested = metadata.get('cpu_affinity_mask')
    result['cpu_affinity_verified'] = (bool(process) and bool(requested) and
        int(requested, 0) != 0 and all(mask and int(mask, 0) == int(requested, 0) for mask in masks))
    if len(process) >= 2:
        elapsed = float(process[-1]['elapsed_s'])-float(process[0]['elapsed_s'])
        result['mean_process_cpu_cores'] = ((float(process[-1]['cpu_time_s'])-float(process[0]['cpu_time_s']))/elapsed) if elapsed > 0 else None
        result['peak_sampled_working_set_bytes'] = max(int(r['working_set_bytes']) for r in process)
        result['median_sampled_working_set_bytes'] = statistics.median(
            int(r['working_set_bytes']) for r in process)
        private = [int(r['private_bytes']) for r in process if r.get('private_bytes')]
        result['median_sampled_private_bytes'] = statistics.median(private) if private else None
    sensors = [r for r in read_csv(root/'amd.csv') if start <= float(r['second']) < end]
    result['amd_raw_sensor_medians'] = {}
    for key in ('gfx_clock_raw', 'mem_clock_raw', 'gfx_activity_raw', 'edge_temp_raw',
                'hotspot_temp_raw', 'asic_power_raw', 'throttler_raw'):
        values = [float(r[key]) for r in sensors if r.get(key) not in (None, '', 'NA')]
        result['amd_raw_sensor_medians'][key] = statistics.median(values) if values else None
    log = read_runtime_log(root)
    result['boot_demo_player_positions'] = tipoff_player_positions(log)
    result['native_gamma_resolve_observed_count'] = max(map(int, re.findall(
        r'\bCH2K8 direct gamma resolves: (\d+)', log)), default=0)
    if metadata.get('compare_gamma_resolve'):
        result['gamma_resolve_comparison'] = compare_gamma_resolve_frames(root, log)
    result['pipeline_creation_log_entries'] = log.count('Creating graphics pipeline state')
    result['rtv_texture_signs_translations'] = log.count('CH2K8 RTV texture signs specialization translated shader')
    result['rtv_static_texture_fetch_translations'] = log.count('CH2K8 RTV static texture fetch specialization translated shader')
    result['shared_upload_trimmed_bytes'] = sum(map(int, re.findall(
        r'CH2K8 shared upload pool trimmed: (\d+) bytes', log)))
    result['placeholder_presentation_skip_entries'] = log.count('Skipping Vulkan frame presentation')
    constant_totals = {}
    stamp = metadata.get('started')
    if stamp:
        begun = datetime.fromisoformat(stamp)
        if metadata.get('vertex_upload_copy') == 'compare':
            result['vertex_upload_comparison'] = summarize_vertex_upload_comparison(log, frames, begun, start, end)
        uploads = []
        uploads_by_source = {}
        video_memory = []
        window_video_memory = []
        sparse_allocations = []
        target_updates = []
        transfer_comparisons = []
        index_phase_starts = {}
        index_phases = []
        index_captures = []
        for line in log.splitlines():
            if not any(marker in line for marker in (
                    'CH2K8_GPU_CONSTANTS ', 'CH2K8 shared uploads:', 'CH2K8 RTV update:',
                    'CH2K8 empty RTV transfer A/B:', 'CH2K8_GPU_MEMORY ',
                    'CH2K8 shared upload source:', 'CH2K8 index upload phase ',
                    'CH2K8 native output capture:', 'CH2K8 sparse shared memory allocation:')):
                continue
            timestamp = re.match(r'\[([^]]+)\]', line)
            if not timestamp:
                continue
            elapsed = (datetime.fromisoformat(timestamp[1]).replace(tzinfo=begun.tzinfo)-begun).total_seconds()
            sparse_allocation = re.search(r'CH2K8 sparse shared memory allocation: (\d+) bytes', line)
            if sparse_allocation:
                sparse_allocations.append((elapsed, int(sparse_allocation[1])))
                continue
            phase_start = re.search(r'CH2K8 index upload phase start: phase=(\d+) frame=(\d+) mode=(off|index)', line)
            if phase_start:
                index_phase_starts[int(phase_start[1])] = (elapsed, int(phase_start[2]), phase_start[3])
                continue
            phase_end = re.search(r'CH2K8 index upload phase end: phase=(\d+) frame=(\d+) requests=(\d+) '
                                  r'copies=(\d+) bytes=(\d+) reused_bytes=(\d+) samples=(\d+) sampled_ns=(\d+)', line)
            if phase_end:
                phase_id, frame, requests, copies, bytes_, reused, samples, sampled_ns = map(int, phase_end.groups())
                if phase_id in index_phase_starts:
                    begin, first_frame, mode = index_phase_starts.pop(phase_id)
                    if start <= begin < elapsed <= end and frame > first_frame and requests and samples:
                        index_phases.append({'phase': phase_id, 'mode': mode, 'window_seconds': [begin, elapsed],
                                             'frames': frame - first_frame, 'requests': requests, 'copies': copies,
                                             'bytes': bytes_, 'reused_bytes': reused, 'samples': samples,
                                             'sampled_ns': sampled_ns})
                continue
            capture = re.search(r'CH2K8 native output capture: .*[/\\](output-\d+\.bmp) success=true$', line)
            if capture:
                index_captures.append((elapsed, capture[1]))
                continue
            memory = re.search(r'CH2K8_GPU_MEMORY local_bytes=(\d+) local_budget_bytes=(\d+) '
                               r'nonlocal_bytes=(\d+) nonlocal_budget_bytes=(\d+)', line)
            if memory:
                sample = tuple(map(int, memory.groups()))
                video_memory.append(sample)
                if start <= elapsed < end:
                    window_video_memory.append((elapsed, sample))
                continue
            if not start <= elapsed < end:
                continue
            transfer = re.search(r'CH2K8 empty RTV transfer A/B: reference_samples=(\d+) reference_ns=(\d+) '
                                 r'bypass_samples=(\d+) bypass_ns=(\d+)', line)
            if transfer:
                transfer_comparisons.append(tuple(map(int, transfer.groups())))
                continue
            target = re.search(r'CH2K8 RTV update: updates=(\d+) eligible=(\d+) repeated=(\d+) '
                               r'samples=(\d+) sampled_ns=(\d+)'
                               r'(?: total_sampled_ns=(\d+) empty_transfer_passes_skipped=(\d+))?', line)
            if target:
                target_updates.append((elapsed, *(int(field or 0) for field in target.groups())))
                continue
            upload = re.search(r'CH2K8 shared uploads: (\d+) bytes in (\d+) copies', line)
            if upload:
                uploads.append(tuple(map(int, upload.groups())))
                continue
            source = re.search(r'CH2K8 shared upload source: (\w+) bytes=(\d+) copies=(\d+) reused_bytes=(\d+)', line)
            if source:
                uploads_by_source.setdefault(source[1], []).append(tuple(map(int, source.groups()[1:])))
                continue
            if 'CH2K8_GPU_CONSTANTS ' not in line:
                continue
            fields = dict(re.findall(r'(\w+)=(\S+)', line.split('CH2K8_GPU_CONSTANTS ', 1)[1]))
            mode = fields['native']
            totals = constant_totals.setdefault(mode, {'bins': 0})
            totals['bins'] += 1
            for key in ('single', 'ranges', 'words', 'skipped', 'skipped_words',
                        'float_uploads', 'system_uploads', 'bool_uploads', 'bulk_packets', 'packet_words',
                        'fast_packets', 'slow_packets', 'fast_words', 'slow_words', 'fast_ns', 'slow_ns'):
                totals[key] = totals.get(key, 0) + int(fields.get(key, 0))
        for totals in constant_totals.values():
            requests = totals['single'] + totals['ranges']
            totals['skipped_request_fraction'] = totals['skipped']/requests if requests else None
            for variant in ('fast', 'slow'):
                words = totals[variant+'_words']
                totals[variant+'_ns_per_word'] = totals[variant+'_ns']/words if words else None
        if metadata.get('native_command_path') == 'compare':
            comparison = summarize_page_refresh_comparison(
                log, frames, begun, start, end, window_video_memory)
            result['native_command_comparison'] = summarize_native_commands(log, comparison)
        elif metadata.get('constant_buffers') == 'compare':
            comparison = summarize_page_refresh_comparison(
                log, frames, begun, start, end, window_video_memory)
            result['constant_buffer_comparison'] = summarize_constant_buffers(log, comparison)
        elif metadata.get('draw_reuse') == 'compare':
            comparison = summarize_page_refresh_comparison(
                log, frames, begun, start, end, window_video_memory)
            result['draw_reuse_comparison'] = summarize_draw_reuse(log, comparison)
        elif metadata.get('native_primitives') == 'compare':
            comparison = summarize_page_refresh_comparison(
                log, frames, begun, start, end, window_video_memory)
            result['native_primitives_comparison'] = summarize_native_primitives(log, comparison)
        elif metadata.get('vertex_residency') == 'compare':
            result['vertex_residency_comparison'] = summarize_page_refresh_comparison(
                log, frames, begun, start, end, window_video_memory)
        elif metadata.get('shared_page_refresh') == 'compare':
            result['shared_page_refresh_comparison'] = summarize_page_refresh_comparison(
                log, frames, begun, start, end, window_video_memory)
        if sparse_allocations:
            result['d3d12_sparse_heap_allocations'] = {
                'count': len(sparse_allocations),
                'bytes_allocated': sum(size for _, size in sparse_allocations),
                'bytes_allocated_before_window': sum(size for at, size in sparse_allocations if at < start),
                'allocations_in_window': sum(start <= at < end for at, _ in sparse_allocations),
            }
        if video_memory:
            result['d3d12_video_memory'] = {'run_samples': len(video_memory),
                                             'window_samples': len(window_video_memory)}
            for name, index in (('local', 0), ('nonlocal', 2)):
                result['d3d12_video_memory'][name] = {
                    'run_peak_usage_bytes': max(sample[index] for sample in video_memory),
                    'window_median_usage_bytes': statistics.median(
                        sample[index] for _, sample in window_video_memory) if window_video_memory else None,
                    'window_peak_usage_bytes': max(
                        (sample[index] for _, sample in window_video_memory), default=None),
                    'window_min_budget_bytes': min(
                        (sample[index + 1] for _, sample in window_video_memory), default=None),
                }
        if uploads:
            result['shared_upload_bins'] = {
                'samples': len(uploads),
                'median_bytes': statistics.median(sample[0] for sample in uploads),
                'median_copies': statistics.median(sample[1] for sample in uploads),
            }
            submissions = (result['guest_submissions'] or {}).get('submissions', 0)
            if submissions:
                result['shared_upload_bins']['bytes_per_guest_submission'] = (
                    sum(sample[0] for sample in uploads) / submissions)
        if uploads_by_source:
            result['shared_upload_sources'] = {
                name: {
                    'samples': len(samples),
                    'median_bytes': statistics.median(sample[0] for sample in samples),
                    'median_copies': statistics.median(sample[1] for sample in samples),
                    'median_reused_bytes': statistics.median(sample[2] for sample in samples),
                }
                for name, samples in uploads_by_source.items()
            }
        if index_phases:
            result['index_upload_comparison'] = summarize_index_upload_comparison(root, frames, index_phases, index_captures)
        if len(transfer_comparisons) >= 2:
            reference_samples, reference_ns, bypass_samples, bypass_ns = (
                last - first for first, last in zip(transfer_comparisons[0], transfer_comparisons[-1]))
            if min(reference_samples, bypass_samples) > 0 and min(reference_ns, bypass_ns) >= 0:
                result['empty_render_target_transfer_comparison'] = {
                    'reference_samples': reference_samples,
                    'reference_mean_ns': reference_ns / reference_samples,
                    'bypass_samples': bypass_samples,
                    'bypass_mean_ns': bypass_ns / bypass_samples,
                }
        if len(target_updates) >= 2:
            duration, updates, eligible, repeated, samples, sampled_ns, total_ns, skipped = (
                last - first for first, last in zip(target_updates[0], target_updates[-1]))
            if duration > 0 and updates > 0 and samples > 0:
                mean_ns = sampled_ns / samples
                result['render_target_updates'] = {
                    'bin_span_seconds': duration, 'updates': updates, 'eligible': eligible,
                    'repeated': repeated, 'samples': samples, 'sampled_mean_ns': mean_ns,
                    'estimated_thread_ms_per_second': mean_ns * updates / duration / 1e6,
                }
                if total_ns:
                    total_mean_ns = total_ns / samples
                    result['render_target_updates'].update(
                        total_sampled_mean_ns=total_mean_ns,
                        estimated_total_thread_ms_per_second=total_mean_ns * updates / duration / 1e6,
                        empty_transfer_passes_skipped=skipped)
    result['shader_constant_bins'] = constant_totals
    result['native_readbacks'] = sorted(p.name for p in root.glob('output-*.bmp'))
    result['native_readback_checks'] = [inspect_native_readback(p) for p in sorted(root.glob('output-*.bmp'))]
    if reference_run is not None:
        comparison = compare_tipoff_readbacks(root, metadata, Path(reference_run),
                                              result['boot_demo_player_positions'])
        result['tipoff_readback_comparison'] = comparison
        result['matched_scene'] = (not comparison['different_player_positions']
                                   and all(check['changed_rgb_pixels'] == 0
                                           for key in ('reference_checks', 'run_checks')
                                           for check in comparison[key]))
    result['limits'] = ('Held-tipoff runs fix the gameplay tick and camera. '
                        'Check captures for frame-level visual equivalence. '
                        'Guest submissions and displayed presents '
                        'can differ from unique game frames. '
                        'Pipeline log counts report creation entries. Sensor values retain tool raw units. '
                        'Unsupported sensors are null. Inspect native readbacks for visual issues.')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--start', type=float)
    parser.add_argument('--end', type=float)
    parser.add_argument('--reference-run', type=Path, help='Compare RGB readbacks to a separate held-tipoff launch')
    args = parser.parse_args()
    try:
        report = summarize_run(args.run, args.start, args.end, args.reference_run)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    if args.reference_run is not None and not report['matched_scene']:
        raise SystemExit(1)
