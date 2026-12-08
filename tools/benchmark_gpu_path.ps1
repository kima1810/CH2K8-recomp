<#
.SYNOPSIS
Bounded remote GPU-backend experiment with native readbacks and local telemetry.
#>
[CmdletBinding()]
param(
    [ValidateSet('d3d12-rov', 'd3d12-rov-batched', 'd3d12-rtv', 'd3d12-rtv-extent', 'vulkan-fbo', 'vulkan-fsi',
                 'vulkan-fbo-batched', 'vulkan-fsi-batched')]
    [string]$Profile = 'd3d12-rov',
    [ValidateRange(50, 900)][int]$DurationSeconds = 55,
    [string]$Executable,
    [string]$GameData,
    [string]$UserData,
    [string]$PresentMon,
    [ValidateSet('default', 'baseline', 'optimized')][string]$NativeConstants = 'default',
    [ValidateSet('default', 'baseline', 'optimized')][string]$NativePackets = 'default',
    [switch]$GpuStats,
    [ValidateSet('default','baseline','optimized','static-fetch')][string]$RtvTextureSigns = 'default',
    [ValidateSet('default','baseline','reuse','verify')][string]$RenderTargetReuse = 'default',
    [ValidateSet('default','baseline','skip','compare')][string]$RenderTargetTransfers = 'default',
    [switch]$NativeGammaResolve,
    [switch]$CompareGammaResolve,
    [ValidateSet('baseline','stream','compare')][string]$VertexUploadCopy = 'baseline',
    [ValidateSet('default','off','on','coalesced','index','index-compare')][string]$SharedUploadReuse = 'default',
    [ValidateSet('default','off','on')][string]$SharedUploadTrim = 'default',
    [ValidateSet('default','refresh','retain','compare')][string]$SharedPageRefresh = 'default',
    [ValidateSet('default','reference','optimized','compare')][string]$VertexResidency = 'default',
    [ValidateSet('default','reference','optimized','compare')][string]$NativePrimitives = 'default',
    [ValidateSet('default','reference','optimized','compare')][string]$DrawReuse = 'default',
    [ValidateSet('default','reference','optimized','compare')][string]$ConstantBuffers = 'default',
    [ValidateSet('default','reference','optimized','compare')][string]$NativeCommandPath = 'default',
    [ValidateSet('default','reference','optimized')][string]$NativeDrawRecording = 'default',
    [ValidateSet('default','reference','optimized')][string]$MemexportResidency = 'default',
    [ValidateSet(0,1,4,16,64)][int]$SharedInvalidationPages = 0,
    [ValidateSet(0,1,2,4)][int]$SparseAllocationMiB = 0,
    [switch]$PresentStats,
    [switch]$StockDemo,
    [switch]$Visible,
    [ValidateRange(0, 0x7FFFFFFFFFFFFFFF)][long]$CpuAffinityMask = 0,
    [ValidateSet('default','baseline','optimized')][string]$PresentPacing = 'default',
    [switch]$Keyboard,
    [ValidateSet('default','synchronous')][string]$ShaderCompilation = 'default',
    [switch]$ColdShaderCache,
    [switch]$PacketCompare,
    [switch]$HotFunctions,
    [ValidateSet('default','baseline','optimized')][string]$NativeGpuWait = 'default',
    [switch]$GpuWaitStats,
    [ValidateSet('default','baseline','optimized','compare')][string]$GeometryBatch = 'default',
    [ValidateSet('default','baseline','optimized','compare')][string]$RamStore = 'default',
    [ValidateSet('default','baseline','optimized')][string]$PixelState = 'default',
    [ValidateSet('default','baseline','optimized')][string]$DepthState = 'default',
    [ValidateSet('default','baseline','optimized')][string]$FullWrite = 'default',
    [ValidateSet('default','baseline','optimized','compare')][string]$VertexFetch = 'default',
    [ValidateSet('default','baseline','optimized')][string]$GuardedVectorStore = 'default',
    [switch]$ValidateOnly
)
$ErrorActionPreference = 'Stop'
$compareIndexUploads = $SharedUploadReuse -eq 'index-compare'
$compareVertexUploads = $VertexUploadCopy -eq 'compare'
$compareVertexResidency = $VertexResidency -eq 'compare'
$compareNativePrimitives = $NativePrimitives -eq 'compare'
$compareDrawReuse = $DrawReuse -eq 'compare'
$compareConstantBuffers = $ConstantBuffers -eq 'compare'
$compareNativeCommandPath = $NativeCommandPath -eq 'compare'
$comparePageRefresh = $SharedPageRefresh -eq 'compare' -or $compareVertexResidency -or $compareNativePrimitives -or $compareDrawReuse -or $compareConstantBuffers -or $compareNativeCommandPath
if (-not $PSBoundParameters.ContainsKey('DurationSeconds')) {
    if ($StockDemo) { $DurationSeconds = 225 }
    elseif ($compareIndexUploads -or $CompareGammaResolve -or $compareVertexUploads -or $comparePageRefresh) {
        $DurationSeconds = 85
    }
}
. (Join-Path $PSScriptRoot 'boot_demo_benchmark.ps1')
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $Executable) { $Executable = Join-Path $repoRoot 'port/out/build/win-amd64-vulkan/ch2k8.exe' }
if (-not $GameData) { $GameData = Join-Path $repoRoot 'work/ch2k8/XBOX/disc' }
$Executable = (Resolve-Path -LiteralPath $Executable).Path
$GameData = (Resolve-Path -LiteralPath $GameData).Path
if ($PresentMon) {
    $PresentMon = (Resolve-Path -LiteralPath $PresentMon).Path
    if (-not (Test-Path -LiteralPath $PresentMon -PathType Leaf)) { throw 'PresentMon must be an executable file.' }
}
if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { throw 'Executable must identify a game build file.' }
if (-not (Test-Path -LiteralPath (Join-Path $GameData 'default.xex') -PathType Leaf)) {
    throw 'GameData must contain the extracted default.xex.'
}
$runRoot = Join-Path $repoRoot ('port/out/render-diagnostics/' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '-gpu-' + $Profile)
$isolatedUserData = -not $UserData
if ($isolatedUserData) { $UserData = Join-Path $runRoot 'userdata' }
$backend = if ($Profile.StartsWith('vulkan')) { 'vulkan' } else { 'd3d12' }
$arguments = @('--gpu_plugin=xenos', "--ch2k8_renderer=$backend",
    "--game_data_root=$GameData", "--user_data_root=$UserData",
    '--resolution=1280x720', '--video_mode_refresh_rate=60',
    '--no-fullscreen', '--no-fullscreen_exclusive',
    "--log_file=$(Join-Path $runRoot 'runtime.log')",
    "--ch2k8_frame_log=$(Join-Path $runRoot 'guest-frames.csv')",
    "--ch2k8_output_capture=$(Join-Path $runRoot 'output')")
$arguments += if ($StockDemo) { '--no-ch2k8_fixed_boot_demo' } else { '--ch2k8_fixed_boot_demo' }
if ($StockDemo) {
    $arguments += '--ch2k8_output_capture_delay=55', '--ch2k8_output_capture_count=16', '--ch2k8_output_capture_interval=10'
} elseif ($CompareGammaResolve) {
    $arguments += '--ch2k8_output_capture_delay=3', '--ch2k8_output_capture_count=22', '--ch2k8_output_capture_interval=1'
} elseif ($compareVertexResidency -or $compareNativePrimitives -or $compareDrawReuse -or $compareConstantBuffers -or $compareNativeCommandPath) {
    $arguments += '--ch2k8_output_capture_delay=4', '--ch2k8_output_capture_count=16', '--ch2k8_output_capture_interval=2'
} elseif ($compareIndexUploads -or $compareVertexUploads -or $comparePageRefresh) {
    $arguments += '--ch2k8_output_capture_delay=4', '--ch2k8_output_capture_count=10', '--ch2k8_output_capture_interval=3'
} else {
    $arguments += '--ch2k8_output_capture_delay=3', '--ch2k8_output_capture_count=2', '--ch2k8_output_capture_interval=12'
}
if ($Profile -like 'd3d12-rtv*') { $arguments += '--render_target_path_d3d12=rtv' }
elseif ($backend -eq 'd3d12') { $arguments += '--render_target_path_d3d12=rov' }
elseif ($Profile -like 'vulkan-fsi*') { $arguments += '--render_target_path_vulkan=fsi' }
else { $arguments += '--render_target_path_vulkan=fbo' }
if ($backend -eq 'd3d12') { $arguments += '--ch2k8_video_memory_stats' }
# Only change the backend's existing primary-buffer submission control. Keep
# explicit waits, coherence/readback controls, and ordering barriers enabled.
if ($Profile.EndsWith('-batched')) { $arguments += "--no-${backend}_submit_on_primary_buffer_end" }
if ($Profile.EndsWith('-extent')) { $arguments += '--execute_unclipped_draw_vs_on_cpu' }
if ($NativeGammaResolve -or $CompareGammaResolve) {
    if ($Profile -notlike 'd3d12-rtv*') { throw 'NativeGammaResolve requires the D3D12 RTV profile.' }
    $arguments += '--ch2k8_native_gamma_resolve'
}
if ($CompareGammaResolve) { $arguments += '--ch2k8_compare_gamma_resolve' }
if ($VertexUploadCopy -ne 'baseline') {
    if ($backend -ne 'd3d12') { throw 'VertexUploadCopy requires D3D12.' }
    $arguments += '--ch2k8_stream_vertex_uploads'
    if ($VertexUploadCopy -eq 'compare') { $arguments += '--ch2k8_compare_vertex_upload_copy' }
}
if ($NativeConstants -eq 'baseline') { $arguments += '--no-ch2k8_native_constants' }
elseif ($NativeConstants -eq 'optimized') { $arguments += '--ch2k8_native_constants' }
if ($GpuStats -or $SparseAllocationMiB) { $arguments += '--ch2k8_gpu_stats' }
if ($RtvTextureSigns -ne 'default') {
    if ($Profile -notlike 'd3d12-rtv*') { throw 'RtvTextureSigns requires the D3D12 RTV profile.' }
    $arguments += if ($RtvTextureSigns -eq 'baseline') {'--no-ch2k8_rtv_texture_signs'} else {'--ch2k8_rtv_texture_signs'}
    $arguments += if ($RtvTextureSigns -eq 'static-fetch') {'--ch2k8_rtv_texture_fetch'} else {'--no-ch2k8_rtv_texture_fetch'}
}
if ($RenderTargetReuse -ne 'default' -or $RenderTargetTransfers -ne 'default') {
    if ($Profile -notlike 'd3d12-rtv*') {
        throw 'RenderTargetReuse and RenderTargetTransfers require the D3D12 RTV profile.'
    }
    $arguments += '--ch2k8_render_target_stats'
}
if ($RenderTargetReuse -ne 'default') {
    $arguments += switch ($RenderTargetReuse) {
        'baseline' { '--no-ch2k8_repeat_render_targets'; '--no-ch2k8_verify_render_targets' }
        'reuse' { '--ch2k8_repeat_render_targets'; '--no-ch2k8_verify_render_targets' }
        'verify' { '--ch2k8_verify_render_targets'; '--no-ch2k8_repeat_render_targets' }
    }
}
if ($RenderTargetTransfers -ne 'default') {
    $arguments += switch ($RenderTargetTransfers) {
        'skip' { '--ch2k8_skip_empty_render_target_transfers'; '--no-ch2k8_compare_empty_render_target_transfers' }
        'baseline' { '--no-ch2k8_skip_empty_render_target_transfers'; '--no-ch2k8_compare_empty_render_target_transfers' }
        'compare' { '--no-ch2k8_skip_empty_render_target_transfers'; '--ch2k8_compare_empty_render_target_transfers' }
    }
}
if ($SharedUploadReuse -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'SharedUploadReuse requires D3D12.' }
    $arguments += if ($SharedUploadReuse -eq 'off') { '--no-ch2k8_reuse_shared_uploads' } else { '--ch2k8_reuse_shared_uploads' }
    $arguments += if ($SharedUploadReuse -eq 'coalesced') { '--ch2k8_coalesce_reused_uploads' } else { '--no-ch2k8_coalesce_reused_uploads' }
    $arguments += if ($SharedUploadReuse -eq 'index' -or $compareIndexUploads) { '--ch2k8_index_upload_reuse' } else { '--no-ch2k8_index_upload_reuse' }
    if ($compareIndexUploads) { $arguments += '--ch2k8_compare_index_upload_reuse' }
}
if ($SharedUploadTrim -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'SharedUploadTrim requires D3D12.' }
    $arguments += if ($SharedUploadTrim -eq 'on') {'--ch2k8_trim_shared_uploads'} else {'--no-ch2k8_trim_shared_uploads'}
}
if ($SharedPageRefresh -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'SharedPageRefresh requires D3D12.' }
    $arguments += switch ($SharedPageRefresh) {
        'refresh' { '--clear_memory_page_state' }
        'retain' { '--no-clear_memory_page_state' }
        'compare' { '--ch2k8_compare_shared_page_refresh' }
    }
}
if ($VertexResidency -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'VertexResidency requires D3D12.' }
    if ($SharedPageRefresh -ne 'default') {
        throw 'Select VertexResidency or SharedPageRefresh for this run.'
    }
    $arguments += switch ($VertexResidency) {
        'reference' { '--clear_memory_page_state'; '--no-ch2k8_vertex_residency' }
        'optimized' { '--clear_memory_page_state'; '--ch2k8_vertex_residency' }
        'compare' { '--clear_memory_page_state'; '--ch2k8_vertex_residency'; '--ch2k8_compare_shared_page_refresh' }
    }
}
if ($NativePrimitives -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'NativePrimitives requires D3D12.' }
    if ($compareNativePrimitives -and ($compareVertexResidency -or $SharedPageRefresh -eq 'compare')) {
        throw 'NativePrimitives compare requires a fixed shared-page policy.'
    }
    $arguments += switch ($NativePrimitives) {
        'reference' { '--no-ch2k8_native_indexed_primitives' }
        'optimized' { '--ch2k8_native_indexed_primitives' }
        'compare' { '--ch2k8_compare_native_indexed_primitives' }
    }
}
if ($DrawReuse -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'DrawReuse requires D3D12.' }
    if ($compareDrawReuse -and ($compareVertexResidency -or $compareNativePrimitives -or $SharedPageRefresh -eq 'compare')) {
        throw 'DrawReuse compare requires fixed residency and primitive options.'
    }
    $arguments += switch ($DrawReuse) {
        'reference' { '--no-ch2k8_draw_reuse' }
        'optimized' { '--ch2k8_draw_reuse' }
        'compare' { '--ch2k8_compare_draw_reuse' }
    }
}
if ($ConstantBuffers -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'ConstantBuffers requires D3D12.' }
    if ($compareConstantBuffers -and ($compareDrawReuse -or $compareVertexResidency -or $compareNativePrimitives -or $SharedPageRefresh -eq 'compare')) {
        throw 'ConstantBuffers compare requires fixed draw, residency, and primitive options.'
    }
    $arguments += switch ($ConstantBuffers) {
        'reference' { '--no-ch2k8_constant_buffers' }
        'optimized' { '--ch2k8_constant_buffers' }
        'compare' { '--ch2k8_compare_constant_buffers' }
    }
}
if ($NativeCommandPath -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'NativeCommandPath requires D3D12.' }
    if ($compareNativeCommandPath -and ($compareConstantBuffers -or $compareDrawReuse -or $compareVertexResidency -or $compareNativePrimitives -or $SharedPageRefresh -eq 'compare')) {
        throw 'NativeCommandPath compare requires fixed draw, residency, primitive and constant-buffer options.'
    }
    $arguments += switch ($NativeCommandPath) {
        'reference' { '--no-ch2k8_native_command_path' }
        'optimized' { '--ch2k8_native_command_path' }
        'compare' { '--ch2k8_compare_native_command_path' }
    }
}
if ($SharedInvalidationPages) {
    if ($backend -ne 'd3d12') { throw 'SharedInvalidationPages requires D3D12.' }
    $arguments += "--ch2k8_shared_invalidation_pages=$SharedInvalidationPages"
}
if ($NativeDrawRecording -ne 'default' -or $MemexportResidency -ne 'default') {
    if ($backend -ne 'd3d12') { throw 'NativeDrawRecording and MemexportResidency require D3D12.' }
    if ($NativeDrawRecording -ne 'default') {
        $arguments += if ($NativeDrawRecording -eq 'optimized') { '--ch2k8_native_draw_records' } else { '--no-ch2k8_native_draw_records' }
    }
    if ($MemexportResidency -ne 'default') {
        $arguments += if ($MemexportResidency -eq 'optimized') { '--ch2k8_batch_memexport_residency' } else { '--no-ch2k8_batch_memexport_residency' }
    }
}
if ($SparseAllocationMiB) {
    if ($backend -ne 'd3d12') { throw 'SparseAllocationMiB requires D3D12.' }
    $arguments += "--ch2k8_sparse_heap_mib=$SparseAllocationMiB"
}
if ($PresentStats) { $arguments += '--ch2k8_present_stats' }
if ($PresentPacing -ne 'default') {
    $arguments += if ($PresentPacing -eq 'baseline') {'--no-ch2k8_native_present_pacing'} else {'--ch2k8_native_present_pacing'}
}
if ($Keyboard) { $arguments += '--mnk_mode' }
if ($ShaderCompilation -eq 'synchronous') { $arguments += '--no-async_shader_compilation' }
if ($ColdShaderCache) { $arguments += '--no-store_shaders' }
if ($PacketCompare) { $arguments += '--ch2k8_packet_compare' }
if ($HotFunctions) { $arguments += "--ch2k8_hot_log=$(Join-Path $runRoot 'hot-functions.csv')" }
if ($NativeGpuWait -ne 'default') { $arguments += if ($NativeGpuWait -eq 'baseline') {'--no-ch2k8_native_gpu_wait'} else {'--ch2k8_native_gpu_wait'} }
if ($GpuWaitStats) { $arguments += '--ch2k8_gpu_wait_stats' }
if ($GeometryBatch -ne 'default') { $arguments += "--ch2k8_geometry_batch=$GeometryBatch" }
if ($RamStore -ne 'default') { $arguments += "--ch2k8_ram_store=$RamStore" }
if ($DepthState -ne 'default') {
    if ($backend -ne 'd3d12') {throw 'DepthState specialization currently requires D3D12.'}
    $arguments += if ($DepthState -eq 'optimized') {'--ch2k8_native_depth_state'} else {'--no-ch2k8_native_depth_state'}
}
if ($GuardedVectorStore -ne 'default') {
    $arguments += if ($GuardedVectorStore -eq 'optimized') {'--ch2k8_guarded_vector_store'} else {'--no-ch2k8_guarded_vector_store'}
}
if ($PixelState -ne 'default') {
    if ($backend -ne 'd3d12') {throw 'PixelState specialization currently requires D3D12.'}
    $arguments += if ($PixelState -eq 'optimized') {'--ch2k8_native_pixel_state'} else {'--no-ch2k8_native_pixel_state'}
}
if ($NativePackets -eq 'baseline') { $arguments += '--no-ch2k8_native_packets' }
elseif ($NativePackets -eq 'optimized') { $arguments += '--ch2k8_native_packets' }
if ($FullWrite -ne 'default') {
    if ($backend -ne 'd3d12') {throw 'FullWrite specialization requires D3D12.'}
    $arguments += if ($FullWrite -eq 'optimized') {'--ch2k8_native_full_write'} else {'--no-ch2k8_native_full_write'}
}
if ($VertexFetch -ne 'default') {
    if ($backend -ne 'd3d12') {throw 'VertexFetch specialization requires D3D12.'}
    $arguments += if ($VertexFetch -eq 'baseline') {'--no-ch2k8_native_vertex_fetch'} else {'--ch2k8_native_vertex_fetch'}
    if ($VertexFetch -eq 'compare') { $arguments += '--ch2k8_vertex_fetch_compare' }
}
foreach ($argument in $arguments) {
    if ($argument.Contains('"')) { throw 'Paths must not contain double quotes.' }
}
$configuration = [ordered]@{
    profile = $Profile; executable = $Executable; arguments = $arguments
    capture_seconds = $DurationSeconds; run_root = $runRoot
    isolated_user_data = $isolatedUserData
    matched_scene = $false
    workload = if ($StockDemo) { 'stock_attract' } else { 'held_tipoff' }
    requested_boot_demo_matchup = if ($StockDemo) { $null } else { 'duke_vs_north_carolina' }
    boot_demo_matchup_verified = $false
    boot_demo_tipoff_verified = $false
    render_target_reuse = $RenderTargetReuse
    render_target_transfers = $RenderTargetTransfers
    native_gamma_resolve = [bool]($NativeGammaResolve -or $CompareGammaResolve)
    compare_gamma_resolve = [bool]$CompareGammaResolve
    vertex_upload_copy = $VertexUploadCopy
    shared_page_refresh = $SharedPageRefresh
    vertex_residency = $VertexResidency
    native_primitives = $NativePrimitives
    draw_reuse = $DrawReuse
    constant_buffers = $ConstantBuffers
    native_command_path = $NativeCommandPath
    native_draw_recording = $NativeDrawRecording
    memexport_residency = $MemexportResidency
    rtv_texture_signs = $RtvTextureSigns
    shared_invalidation_pages = $SharedInvalidationPages
    sparse_allocation_mib = $SparseAllocationMiB
    shared_upload_trim = $SharedUploadTrim
    shared_upload_reuse = $SharedUploadReuse
    presentmon = $PresentMon
    visible_window = [bool]$Visible
    cpu_affinity_mask = ('0x{0:x}' -f $CpuAffinityMask)
}
if ($ValidateOnly) { $configuration | ConvertTo-Json -Depth 4; return }
if (Get-Process ch2k8 -ErrorAction SilentlyContinue) { throw 'CH2K8 is already running.' }
New-Item -ItemType Directory -Path $runRoot | Out-Null
if ($isolatedUserData) { New-Item -ItemType Directory -Path $UserData | Out-Null }
$configuration.started = (Get-Date).ToString('o')
$configuration.executable_sha256 = (Get-FileHash -LiteralPath $Executable).Hash
$configuration.runtime_binaries_sha256 = @{}
foreach ($binary in (Get-ChildItem -LiteralPath (Split-Path $Executable) -Filter '*.dll' -File)) {
    $configuration.runtime_binaries_sha256[$binary.Name] = (Get-FileHash -LiteralPath $binary.FullName).Hash
}
$game = $null
$telemetry = $null
$presentTrace = $null
$writer = $null
$observedAffinity = @{}
$stoppedAtLimit = $false
try {
    $windowStyle = if ($Visible) { 'Normal' } else { 'Hidden' }
    if ($PresentMon) {
        $configuration.presentmon_origin_qpc_ms =
            [Diagnostics.Stopwatch]::GetTimestamp() * 1000.0 / [Diagnostics.Stopwatch]::Frequency
    }
    $game = Start-Process -FilePath $Executable -WorkingDirectory (Split-Path $Executable) -ArgumentList ($arguments | ForEach-Object { '"' + $_ + '"' }) -WindowStyle $windowStyle -PassThru
    if ($CpuAffinityMask) { $game.ProcessorAffinity = [IntPtr]$CpuAffinityMask }
    $configuration.process_id = $game.Id
    if ($PresentMon) {
        $traceArguments = @('--process_id', $game.Id, '--session_name', "CH2K8-Bench-$($game.Id)",
            '--output_file', ('"' + (Join-Path $runRoot 'presentmon.csv') + '"'),
            '--v2_metrics', '--qpc_time_ms', '--no_console_stats', '--no_track_input',
            '--set_circular_buffer_size', '8192',
            '--terminate_on_proc_exit', '--timed', $DurationSeconds, '--terminate_after_timed')
        $traceOptions = @{
            FilePath = $PresentMon; ArgumentList = $traceArguments; WindowStyle = 'Hidden'
            RedirectStandardOutput = Join-Path $runRoot 'presentmon-stdout.txt'
            RedirectStandardError = Join-Path $runRoot 'presentmon-stderr.txt'
            PassThru = $true
        }
        $presentTrace = Start-Process @traceOptions
    }
    $configuration | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $runRoot 'run.json') -Encoding utf8
    Write-Host "GPU experiment: $Profile; PID $($game.Id); local output: $runRoot"
    $adl = Join-Path $repoRoot 'work/tooling/adl/amd_telemetry.exe'
    if (Test-Path -LiteralPath $adl) {
        $telemetry = Start-Process -FilePath $adl -ArgumentList @([string]$DurationSeconds) -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'amd.csv') -RedirectStandardError (Join-Path $runRoot 'amd-errors.txt') -PassThru
    }
    $writer = [System.IO.StreamWriter]::new((Join-Path $runRoot 'process.csv'), $false)
    $writer.AutoFlush = $true
    $writer.WriteLine('elapsed_s,cpu_time_s,working_set_bytes,threads,cpu_affinity_mask,private_bytes')
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    while (-not $game.HasExited -and $timer.Elapsed.TotalSeconds -lt $DurationSeconds) {
        $game.Refresh()
        if ($game.HasExited) { break }
        # The SDK initializes its host affinity after process creation. Reapply
        # a diagnostic restriction if that initialization widened the mask.
        if ($CpuAffinityMask -and $game.ProcessorAffinity.ToInt64() -ne $CpuAffinityMask) {
            $game.ProcessorAffinity = [IntPtr]$CpuAffinityMask
        }
        $effectiveAffinity = '0x{0:x}' -f $game.ProcessorAffinity.ToInt64()
        $observedAffinity[$effectiveAffinity] = $true
        $writer.WriteLine([string]::Format([cultureinfo]::InvariantCulture,
            '{0:F3},{1:F3},{2},{3},{4},{5}', $timer.Elapsed.TotalSeconds,
            $game.TotalProcessorTime.TotalSeconds, $game.WorkingSet64, $game.Threads.Count,
            $effectiveAffinity, $game.PrivateMemorySize64))
        Start-Sleep -Milliseconds 500
    }
    if (-not $game.HasExited) { $stoppedAtLimit = $true; $game.Kill() }
    $game.WaitForExit()
    $configuration.exit_code = $game.ExitCode
} finally {
    if ($writer) { $writer.Dispose() }
    # Stop only children started by this invocation, including on cancellation.
    if ($game -and -not $game.HasExited) { $game.Kill(); $game.WaitForExit() }
    if ($presentTrace) {
        if (-not $presentTrace.WaitForExit(8000)) {
            Write-Warning 'PresentMon is still flushing and has a separate capture timeout.'
        } elseif ($presentTrace.ExitCode -ne 0) {
            Write-Warning 'PresentMon failed. See presentmon-stderr.txt in the run directory.'
        }
    }
    if ($telemetry -and -not $telemetry.HasExited) { $telemetry.Kill(); $telemetry.WaitForExit() }
    $configuration.stopped_at_limit = $stoppedAtLimit
    $configuration.finished = (Get-Date).ToString('o')
    $configuration.observed_cpu_affinity_masks = @($observedAffinity.Keys | Sort-Object)
    $runtimeLog = Join-Path $runRoot 'runtime.log'
    $demoTeamIndices = @(Get-VerifiedBootDemoTeamIndices $runtimeLog)
    if ($demoTeamIndices.Count -eq 2) {
        $configuration.boot_demo_matchup_verified = $true
        $configuration.boot_demo_team_indices = $demoTeamIndices
    }
    $tipoff = Get-BootDemoTipoffTime $runtimeLog
    if ($tipoff) {
        $processStart = [datetimeoffset]::Parse($configuration.started).LocalDateTime
        $tipoffSeconds = ($tipoff - $processStart).TotalSeconds
        $configuration.boot_demo_tipoff_seconds = $tipoffSeconds
        $configuration.boot_demo_tipoff_verified = $true
        $windowStart = [Math]::Ceiling($tipoffSeconds + 5)
        $windowLength = if ($compareIndexUploads -or $compareVertexUploads -or $comparePageRefresh) { 45 } else { 20 }
        $windowEnd = [Math]::Min($windowStart + $windowLength, $DurationSeconds)
        if ($windowEnd - $windowStart -ge 10) {
            $configuration.stable_window_seconds = @($windowStart, $windowEnd)
        }
    }
    $configuration | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $runRoot 'run.json') -Encoding utf8
}
if ($StockDemo) {
    if (-not $configuration.stopped_at_limit) {
        throw "The game exited before the stock attract-mode observation ended. Raw captures: $runRoot"
    }
    Write-Host 'Stock attract-mode observation finished. Use the readbacks to identify the gameplay window.'
    return
}
if (-not $configuration.boot_demo_matchup_verified) {
    throw "The game did not confirm the Duke and North Carolina boot demo matchup. Raw captures: $runRoot"
}
if (-not $configuration.stopped_at_limit -or -not $configuration.stable_window_seconds) {
    throw "The game did not complete a held-tipoff measurement window. Raw captures: $runRoot"
}
Write-Host 'The boot demo matchup and held tipoff were verified. Check the native readbacks before comparing renderers.'
$python = Join-Path $repoRoot 'port/out/python-env/Scripts/python.exe'
if (Test-Path -LiteralPath $python) {
    & $python (Join-Path $PSScriptRoot 'summarize_gpu_run.py') $runRoot
    if ($LASTEXITCODE) { throw 'GPU run summary failed; raw local outputs were preserved.' }
}
