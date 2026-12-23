param(
    [ValidateSet('update', 'reprocess', 'resume', 'review', 'publish', 'check', 'check-cookies', 'cleanup')][string]$Action = 'update',
    [ValidateRange(1, 20)][int]$MaxVideos = 20,
    [string[]]$Batch,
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
    if ($SkipReview) { $pipelineArgs += '--skip-review' }
    & $pythonExe @pipelineArgs
    if ($LASTEXITCODE -ne 0) {
        throw 'FAILED: the command did not finish successfully. Processing stops on the first failed recording. Read the detailed error and progress counts above; staged work is preserved for -Action resume.'
    }
} finally { Pop-Location }
