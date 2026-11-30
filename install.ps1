# Install Flashbacks on Windows, with no Python setup needed.
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/nakuljadeja08/valorant-highlights/main/install.ps1 | iex"
#
# What it does, step by step (each is skipped when already done):
#   1. installs uv, the tool that installs Flashbacks and the Python it runs on
#      (https://docs.astral.sh/uv/; it doesn't change any Python you already have);
#   2. installs ffmpeg with winget (Gyan.FFmpeg), which Flashbacks uses to read
#      and render video;
#   3. installs Flashbacks itself as the `flashbacks` command.
# Run it again to update Flashbacks. Uninstall with:  uv tool uninstall flashbacks

$ErrorActionPreference = "Stop"
$Repo = "git+https://github.com/nakuljadeja08/valorant-highlights"

function Test-Command($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

function Update-Path {
    # pick up what the installers just added, without opening a new terminal
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "Machine")
}

Write-Host "Installing Flashbacks..." -ForegroundColor Cyan

# 1. uv
if (-not (Test-Command uv)) {
    Write-Host "- installing uv"
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    Update-Path
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

# 2. ffmpeg (Flashbacks also finds a winget install that isn't on PATH yet)
$wingetFfmpeg = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg*" -ErrorAction SilentlyContinue
if (-not (Test-Command ffmpeg) -and -not $wingetFfmpeg) {
    if (Test-Command winget) {
        Write-Host "- installing ffmpeg (winget may ask you to accept its terms)"
        winget install --id Gyan.FFmpeg --exact --source winget
        Update-Path
    } else {
        Write-Host "- ffmpeg not found, and winget isn't available to install it." -ForegroundColor Yellow
        Write-Host "  Download a 'full' build from https://www.gyan.dev/ffmpeg/builds/, unzip it,"
        Write-Host "  and set FFMPEG_DIR to its bin folder. Flashbacks will tell you if it can't find it."
    }
}

# 3. Flashbacks
Write-Host "- installing Flashbacks"
uv tool install --force $Repo
uv tool update-shell | Out-Null
Update-Path
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"

Write-Host ""
flashbacks check
Write-Host ""
Write-Host "Done. Start Flashbacks any time by typing  flashbacks  in a new terminal." -ForegroundColor Green
Write-Host "Starting it now..."
flashbacks
