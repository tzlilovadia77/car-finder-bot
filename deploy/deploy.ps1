# Copies the bot to the server and starts it there.
# Usage: powershell -ExecutionPolicy Bypass -File deploy\deploy.ps1 -Ip 1.2.3.4 -Key "$HOME\Downloads\carbot_key.pem"
param(
    [Parameter(Mandatory = $true)][string]$Ip,
    [Parameter(Mandatory = $true)][string]$Key,
    [string]$User = "azureuser"
)
$ErrorActionPreference = "Stop"

if (-not (Test-Path $Key)) { throw "Key file not found: $Key" }
$Key = (Resolve-Path $Key).Path

# Two copies of the bot cannot run together with the same Telegram token
$running = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match '(^|[\\/\s"])bot\.py' }
if ($running) { throw "The bot is still running on this computer. Stop it first, then run this again." }

# ssh refuses a key file that other Windows users can read
icacls $Key /inheritance:r /grant:r "$(whoami):F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not set permissions on the key file" }

$target = "$User@$Ip"
$opts = @("-i", $Key, "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20")

Push-Location (Join-Path $PSScriptRoot "..\bot")
try {
    $files = @("bot.py", "requirements.txt", ".env", "knowledge/buying_guide.md", "../deploy/setup.sh")
    if (Test-Path "sessions.json") { $files += "sessions.json" }
    foreach ($f in $files) { if (-not (Test-Path $f)) { throw "Missing file: $f" } }

    Write-Host "Connecting to the server..."
    ssh @opts $target "rm -rf carbot-upload && mkdir -m 700 carbot-upload"
    if ($LASTEXITCODE -ne 0) { throw "Could not connect to the server" }

    Write-Host "Copying files..."
    scp @opts $files "${target}:carbot-upload/"
    if ($LASTEXITCODE -ne 0) { throw "Copying failed" }

    Write-Host "Installing (takes a few minutes)..."
    ssh @opts $target "sed -i 's/\r`$//' carbot-upload/setup.sh && bash carbot-upload/setup.sh"
    if ($LASTEXITCODE -ne 0) { throw "Installation failed, see the lines above" }
}
finally { Pop-Location }
