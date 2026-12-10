function Get-VerifiedBootDemoTeamIndices([string]$RuntimeLog) {
    if (-not (Test-Path -LiteralPath $RuntimeLog -PathType Leaf)) { return }
    $matchups = @(Select-String -LiteralPath $RuntimeLog -SimpleMatch 'CH2K8_BOOT_DEMO ')
    $unexpectedMatchups = @($matchups | Where-Object {
        $_.Line -notmatch '\bCH2K8_BOOT_DEMO matchup=duke_vs_north_carolina first_team=11 second_team=16\s*$'
    })
    if ($matchups.Count -gt 0 -and $unexpectedMatchups.Count -eq 0) { return @(11, 16) }
}

function Get-BootDemoTipoffTime([string]$RuntimeLog) {
    if (-not (Test-Path -LiteralPath $RuntimeLog -PathType Leaf)) { return }
    $marker = @(Select-String -LiteralPath $RuntimeLog -Pattern '^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\].*\bCH2K8_BOOT_DEMO_TIPOFF held phase=6\b')
    if ($marker.Count -eq 1) {
        return [datetime]::ParseExact($marker[0].Matches[0].Groups[1].Value,
            'yyyy-MM-dd HH:mm:ss.fff', [cultureinfo]::InvariantCulture)
    }
}
