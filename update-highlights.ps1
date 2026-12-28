param(
    [ValidateSet('update', 'reprocess', 'resume', 'review', 'publish', 'check', 'check-cookies', 'cleanup')][string]$Action = 'update',
    [ValidateRange(1, 20)][int]$MaxVideos = 20,
    [string[]]$Batch,
    [ValidateNotNullOrEmpty()][string[]]$Player,
    [string]$CookiesFile,
    [switch]$SkipReview
)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $pythonExe = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (!(Test-Path -LiteralPath $pythonExe)) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
        & $pythonExe -m pip install -r pipeline/requirements.txt
        if ($LASTEXITCODE -ne 0) { throw 'Could not install video tools.' }
    }
    foreach ($tool in $(if ($Action -in @('update', 'reprocess', 'resume')) { @('ffmpeg', 'ffprobe', 'node') } else { @() })) {
        if (!(Get-Command $tool -ErrorAction SilentlyContinue)) { throw "Install $tool and add it to PATH before running this command." }
    }
    $pipelineArgs = @('-m', 'pipeline.local', $Action, '--max-videos', $MaxVideos)
    if ($CookiesFile) { $pipelineArgs += @('--cookies-file', $CookiesFile) }
    foreach ($batchPath in $Batch) { $pipelineArgs += @('--batch', $batchPath) }
    foreach ($playerQuery in $Player) { $pipelineArgs += @('--player', $playerQuery) }
    if ($SkipReview) { $pipelineArgs += '--skip-review' }
    & $pythonExe @pipelineArgs
    if ($LASTEXITCODE -ne 0) {
        if ($Action -eq 'publish') {
            throw 'PUBLICATION FAILED: do not assume the highlights are live. Your saved selection is preserved. Read the error above, resolve it, then retry the same -Action publish command. No re-analysis is needed.'
        }
        throw 'FAILED: the command did not finish successfully. Do not assume anything was published. Read the detailed error above; staged work is preserved. Resume processing with -Action resume, or retry a saved selection with -Action publish.'
    }
} finally { Pop-Location }
