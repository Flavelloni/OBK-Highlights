param(
    [ValidateSet('update', 'reprocess', 'resume', 'review', 'publish', 'check')][string]$Action = 'update',
    [ValidateRange(1, 20)][int]$MaxVideos = 20,
    [string[]]$Batch,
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
    foreach ($tool in @('ffmpeg', 'ffprobe', 'node')) {
        if (!(Get-Command $tool -ErrorAction SilentlyContinue)) { throw "Install $tool and add it to PATH before running this command." }
    }
    $pipelineArgs = @('-m', 'pipeline.local', $Action, '--max-videos', $MaxVideos)
    foreach ($batchPath in $Batch) { $pipelineArgs += @('--batch', $batchPath) }
    if ($SkipReview) { $pipelineArgs += '--skip-review' }
    & $pythonExe @pipelineArgs
    if ($LASTEXITCODE -ne 0) { throw 'Update did not finish. See the message above; staged batches can be resumed.' }
} finally { Pop-Location }
