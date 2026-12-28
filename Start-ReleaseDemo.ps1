[CmdletBinding()]
param(
    [switch]$GitHub,
    [switch]$Explain,
    [ValidateNotNullOrEmpty()]
    [string]$PullRequest
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create and install the project virtual environment first.'
}

$previousKey = $env:OPENAI_API_KEY
$demoArgs = @()
try {
    if ($GitHub) { $demoArgs += '--github' }
    if ($PSBoundParameters.ContainsKey('PullRequest')) { $demoArgs += @('--pr', "$PullRequest") }
    if ($Explain) {
        if (-not $env:OPENAI_API_KEY) {
            $root = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
            $credentialPath = @('DhakaPropertyRAG/openai-key.clixml', 'LightningDocs-RAG/openai-key.clixml') |
                ForEach-Object { Join-Path $root $_ } |
                Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
                Select-Object -First 1
            if (-not $credentialPath) { throw 'Set OPENAI_API_KEY or configure your saved Dhaka app key first.' }
            $credential = Import-Clixml -LiteralPath $credentialPath
            if ($credential -isnot [PSCredential]) { throw 'The saved OpenAI credential could not be read.' }
            $env:OPENAI_API_KEY = $credential.GetNetworkCredential().Password
        }
        $demoArgs += '--explain'
    }
    & $python (Join-Path $PSScriptRoot 'scripts/demo.py') @demoArgs
    if ($LASTEXITCODE) { throw "The MCP demo exited with code $LASTEXITCODE." }
} finally {
    if ($null -eq $previousKey) {
        Remove-Item Env:OPENAI_API_KEY -ErrorAction SilentlyContinue
    } else {
        $env:OPENAI_API_KEY = $previousKey
    }
}
