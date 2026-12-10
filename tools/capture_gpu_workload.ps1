<# Bounded, process-scoped D3D12 capture. No game input is required. #>
[CmdletBinding()]
param(
    [ValidateSet('baseline','optimized')][string]$ShaderState = 'baseline',
    [ValidateSet('default','baseline','optimized')][string]$DepthState = 'default',
    [ValidateSet('default','baseline','optimized')][string]$FullWrite = 'default',
    [ValidateSet('default','baseline','optimized','compare')][string]$VertexFetch = 'default',
    [switch]$DumpShaders,
    [ValidateRange(0,600)][int]$DelaySeconds = 120,
    [ValidateRange(40,900)][int]$DurationSeconds = 200,
    [string]$Executable, [string]$GameData, [string]$RenderDoc,
    [switch]$Keyboard,
    [switch]$GpuStats,
    [switch]$ManualTrigger,
    [switch]$FixedBootDemo,
    [ValidateSet('rov','rtv-extent')][string]$RenderTargetPath = 'rov',
    [switch]$NativeGammaResolve,
    [switch]$ValidateOnly
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'boot_demo_benchmark.ps1')
if ($FixedBootDemo) {
    if (-not $PSBoundParameters.ContainsKey('DelaySeconds')) { $DelaySeconds = 4 }
    if (-not $PSBoundParameters.ContainsKey('DurationSeconds')) { $DurationSeconds = 65 }
} elseif ($DelaySeconds -lt 20) {
    throw 'DelaySeconds must be at least 20 seconds outside the fixed boot demo.'
}
if ($DurationSeconds -lt $DelaySeconds+20) { throw 'Duration must exceed capture delay by at least 20 seconds.' }
$repo = Split-Path -Parent $PSScriptRoot
if (!$Executable) {$Executable=Join-Path $repo 'port/out/build/win-amd64-vulkan/ch2k8.exe'}
if (!$GameData) {$GameData=Join-Path $repo 'work/ch2k8/XBOX/disc'}
if (!$RenderDoc) {$RenderDoc=Join-Path $repo 'work/tooling/renderdoc-1.47/RenderDoc_1.47_64/renderdoccmd.exe'}
$Executable=(Resolve-Path -LiteralPath $Executable).Path
$GameData=(Resolve-Path -LiteralPath $GameData).Path
$RenderDoc=(Resolve-Path -LiteralPath $RenderDoc).Path
if (!(Test-Path -LiteralPath (Join-Path $GameData 'default.xex'))) {throw 'GameData must contain default.xex.'}
$run=Join-Path $repo ('port/out/render-diagnostics/'+(Get-Date -Format 'yyyyMMdd-HHmmss-fff')+'-capture-'+$ShaderState)
$userData = if ($FixedBootDemo) { Join-Path $run 'userdata' } else { Join-Path $repo 'port/userdata' }
$target = if ($RenderTargetPath -eq 'rtv-extent') { 'rtv' } else { 'rov' }
$outputDelay = if ($FixedBootDemo) { 5 } else { $DelaySeconds + 10 }
$arguments=@('capture','-d',(Split-Path $Executable),$Executable,
    '--gpu_plugin=xenos','--ch2k8_renderer=d3d12',"--render_target_path_d3d12=$target",
    "--game_data_root=$GameData","--user_data_root=$userData",
    '--resolution=1280x720','--no-fullscreen','--no-fullscreen_exclusive',
    "--log_file=$run/runtime.log","--ch2k8_frame_log=$run/guest-frames.csv",
    "--ch2k8_gpu_capture=$run/device","--ch2k8_gpu_capture_delay=$DelaySeconds",
    "--ch2k8_output_capture=$run/output",'--ch2k8_output_capture_count=1',
    "--ch2k8_output_capture_delay=$outputDelay")
if ($FixedBootDemo) { $arguments += '--ch2k8_fixed_boot_demo' }
if ($RenderTargetPath -eq 'rtv-extent') { $arguments += '--execute_unclipped_draw_vs_on_cpu' }
if ($NativeGammaResolve) {
    if ($RenderTargetPath -ne 'rtv-extent') { throw 'NativeGammaResolve requires the RTV capture path.' }
    $arguments += '--ch2k8_native_gamma_resolve'
}
$arguments += if($ShaderState -eq 'optimized') {'--ch2k8_native_pixel_state'} else {'--no-ch2k8_native_pixel_state'}
if($DepthState -ne 'default') {
    $arguments += if($DepthState -eq 'optimized') {'--ch2k8_native_depth_state'} else {'--no-ch2k8_native_depth_state'}
}
if($Keyboard) {$arguments += '--mnk_mode'}
if($GpuStats) {$arguments += '--ch2k8_gpu_stats'}
if($ManualTrigger) {$arguments += "--ch2k8_gpu_capture_trigger=$run/capture.trigger"}
if ($FullWrite -ne 'default') {
    $arguments += if ($FullWrite -eq 'optimized') {'--ch2k8_native_full_write'} else {'--no-ch2k8_native_full_write'}
}
if ($VertexFetch -ne 'default') {
    $arguments += if ($VertexFetch -eq 'baseline') {'--no-ch2k8_native_vertex_fetch'} else {'--ch2k8_native_vertex_fetch'}
    if ($VertexFetch -eq 'compare') { $arguments += '--ch2k8_vertex_fetch_compare' }
}
if ($DumpShaders) { $arguments += @("--dump_shaders=$run/shaders", '--d3d12_dxbc_disasm', '--no-store_shaders') }
foreach($argument in $arguments) {if($argument.Contains('"')) {throw 'Arguments must not contain double quotes.'}}
$configuration=@{arguments=$arguments;run_root=$run;shader_state=$ShaderState;duration_seconds=$DurationSeconds;manual_trigger=[bool]$ManualTrigger;matched_scene=$false}
$configuration.render_target_path = $RenderTargetPath
$configuration.native_gamma_resolve = [bool]$NativeGammaResolve
$configuration.boot_demo_matchup_verified = $false
$configuration.boot_demo_tipoff_verified = $false
if ($FixedBootDemo) { $configuration.requested_boot_demo_matchup = 'duke_vs_north_carolina' }
$configuration.capture_delay_origin = if ($FixedBootDemo) { 'held_tipoff' } else { 'runtime_setup' }
if($ValidateOnly) {$configuration | ConvertTo-Json -Depth 4;return}
if(Get-Process ch2k8 -ErrorAction SilentlyContinue) {throw 'CH2K8 is already running.'}
New-Item -ItemType Directory -Path $run | Out-Null
if ($FixedBootDemo) { New-Item -ItemType Directory -Path $userData | Out-Null }
$started=Get-Date
$configuration.started=$started.ToString('o')
$configuration.executable_sha256=(Get-FileHash -LiteralPath $Executable).Hash
$configuration.gpu_sha256=(Get-FileHash -LiteralPath (Join-Path (Split-Path $Executable) 'rexgpu-xenos.dll')).Hash
$game=$null
try {
    $launcher=Start-Process -FilePath $RenderDoc -ArgumentList ($arguments | ForEach-Object {'"'+$_+'"'}) -WindowStyle Hidden -PassThru -RedirectStandardOutput ($run+'/capture-tool.txt')
    $timer=[Diagnostics.Stopwatch]::StartNew()
    while(!$game -and $timer.Elapsed.TotalSeconds -lt 10) {
        $candidates=@(Get-Process ch2k8 -ErrorAction SilentlyContinue | Where-Object {$_.StartTime -ge $started -and $_.Path -eq $Executable})
        if($candidates.Count -gt 1) {throw 'Ambiguous capture target.'}
        if($candidates.Count -eq 1) {$game=$candidates[0];break}
        Start-Sleep -Milliseconds 200
    }
    if(!$game) {throw 'Injected game did not start.'}
    $configuration.process_id=$game.Id
    $configuration | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath ($run+'/run.json')
    Write-Host "GPU capture PID $($game.Id): $run"
    while(!$game.HasExited -and $timer.Elapsed.TotalSeconds -lt $DurationSeconds) {
        Start-Sleep -Milliseconds 500;$game.Refresh()
    }
} finally {
    if($game -and !$game.HasExited) {$game.Kill();$game.WaitForExit()}
    $configuration.finished=(Get-Date).ToString('o')
    if ($FixedBootDemo) {
        $runtimeLog = Join-Path $run 'runtime.log'
        $demoTeamIndices = @(Get-VerifiedBootDemoTeamIndices $runtimeLog)
        if ($demoTeamIndices.Count -eq 2) {
            $configuration.boot_demo_matchup_verified = $true
            $configuration.boot_demo_team_indices = $demoTeamIndices
        }
        if (Get-BootDemoTipoffTime $runtimeLog) {
            $tipoff = Select-String -LiteralPath $runtimeLog -SimpleMatch 'CH2K8_BOOT_DEMO_TIPOFF held phase=6'
            $capture = Select-String -LiteralPath $runtimeLog -SimpleMatch 'CH2K8 GPU capture: starting timed device capture' | Select-Object -First 1
            $configuration.boot_demo_tipoff_verified = [bool]($capture -and $capture.LineNumber -gt $tipoff.LineNumber)
        }
    }
    $capturePath = Join-Path $run 'device_capture.rdc'
    if (Test-Path -LiteralPath $capturePath -PathType Leaf) {
        $configuration.capture_sha256 = (Get-FileHash -LiteralPath $capturePath).Hash
    }
    $configuration | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath ($run+'/run.json')
}
if(!$configuration.capture_sha256) {throw "No capture produced; inspect $run"}
if ($FixedBootDemo -and -not $configuration.boot_demo_matchup_verified) {
    throw "The game did not confirm the Duke and North Carolina boot demo matchup. Raw capture: $run"
}
if ($FixedBootDemo -and -not $configuration.boot_demo_tipoff_verified) {
    throw "The GPU capture did not begin after the held tipoff. Raw capture: $run"
}
Get-ChildItem -LiteralPath $run | Select-Object Name,Length
