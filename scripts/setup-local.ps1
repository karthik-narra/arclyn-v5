# Explicit opt-in download for Windows x64. Nothing is installed globally.
$ErrorActionPreference = 'Stop'
$dir = Join-Path $PSScriptRoot '..\models\local'
if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
if ((Get-Item -LiteralPath $dir).PSDrive.Free -lt 2300000000) { throw 'Need at least 2.3 GB free' }

function Get-VerifiedAsset($Name, $Url, $Hash) {
    $dest = Join-Path $dir $Name
    if (-not (Test-Path -LiteralPath $dest)) {
        curl.exe --fail --silent --show-error --location --proto '=https' --retry 2 --max-time 1200 --continue-at - --output "$dest.part" $Url
        if ($LASTEXITCODE -ne 0) { throw "Download failed for $Name" }
        if ((Get-FileHash -LiteralPath "$dest.part").Hash -ne $Hash) { throw "Integrity failure for $Name" }
        Move-Item -LiteralPath "$dest.part" -Destination $dest
    }
    if ((Get-FileHash -LiteralPath $dest).Hash -ne $Hash) { throw "Integrity failure for $Name" }
    Write-Output "Verified $Name"
}

Get-VerifiedAsset 'cpu.zip' 'https://github.com/ggml-org/llama.cpp/releases/download/b13494/llama-b13494-bin-win-cpu-x64.zip' '60d3182c9ef369847771545e47a28904823e3309ca5c36044f1ab503c00acf9f'
if (-not (Test-Path "$dir\runtime")) { Expand-Archive -LiteralPath "$dir\cpu.zip" -DestinationPath "$dir\runtime" }
Get-VerifiedAsset 'bge.gguf' 'https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf/resolve/d32f8c040ea3b516330eeb75b72bcc2d3a780ab7/bge-small-en-v1.5-f16.gguf' 'f0b2fef971e8366438bfd2d9aefea1b0115919389448806d290237f638bae999'
Get-VerifiedAsset 'small.gguf' 'https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/ebb2015119c907b064c512bf053e945850b5875f/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf' '1d9614638d18024d0fbb36575a15f1302a3adf044df10345688ec4f6e1c4ff32'
Get-VerifiedAsset 'coder.gguf' 'https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/resolve/f86cb2c1fa58255f8052cc32aeede1b7482d4361/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf' 'cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046'
