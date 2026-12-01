# Install Flashbacks on Windows, with no Python (or git) setup needed.
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/nakuljadeja08/valorant-highlights/main/install.ps1 | iex"
#
# What it does, step by step (each is skipped when already done):
#   1. installs uv, the tool that installs Flashbacks and the Python it runs on
#      (https://docs.astral.sh/uv/; it doesn't change any Python you already have);
#   2. installs ffmpeg with winget (Gyan.FFmpeg), which Flashbacks uses to read
#      and render video;
#   3. installs Flashbacks itself as the `flashbacks` command, then starts it.
# Run it again to update Flashbacks. Uninstall with:  uv tool uninstall flashbacks
#
# Settings, for testing or for a different copy (all optional):
#   FLASHBACKS_SOURCE    what to install: a folder, a .zip URL, a git+ URL
#                        (default: the main branch as a .zip, so git isn't needed)
#   FLASHBACKS_NO_START  set to 1 to finish without starting Flashbacks
#   UV_NO_MODIFY_PATH    set to 1 to leave your PATH alone (uv's own setting)

# Everything runs in its own scope: `irm | iex` runs a script in your terminal's
# session, and nothing here (settings, functions) should stay behind in it.
& {
    $ErrorActionPreference = "Stop"
    $Source = if ($env:FLASHBACKS_SOURCE) { $env:FLASHBACKS_SOURCE } else {
        "https://github.com/nakuljadeja08/valorant-highlights/archive/refs/heads/main.zip" }

    function Test-FlashbacksCommand($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

    function Add-FlashbacksPath([string[]]$dirs) {
        # put folders first on this session's PATH (keeping what's there), so
        # what was just installed is found without opening a new terminal
        $have = $env:Path -split ";"
        foreach ($d in $dirs) {
            if ($d -and (Test-Path $d) -and ($have -notcontains $d)) { $env:Path = "$d;$env:Path" }
        }
    }

    function Add-FlashbacksSavedPath {
        # what installers saved to the user / machine PATH since this terminal opened
        Add-FlashbacksPath (([Environment]::GetEnvironmentVariable("Path", "User") + ";" +
                   [Environment]::GetEnvironmentVariable("Path", "Machine")) -split ";")
    }

    function Stop-FlashbacksInstall($message) {
        Write-Host ""
        Write-Host $message -ForegroundColor Red
        Write-Host "Flashbacks wasn't installed. Ask for help at https://github.com/nakuljadeja08/valorant-highlights/issues"
        throw "flashbacks-install-stopped"     # caught below: no PowerShell error dump
    }

    # where uv's installer puts uv: UV_INSTALL_DIR, else XDG_BIN_HOME, else ~/.local/bin
    $uvDirs = @("$env:USERPROFILE\.local\bin", $env:XDG_BIN_HOME, $env:UV_INSTALL_DIR)   # last ends up first

    try {
    Write-Host "Installing Flashbacks..." -ForegroundColor Cyan

    # 1. uv (it may be installed but not on this terminal's PATH yet)
    Add-FlashbacksPath $uvDirs
    if (-not (Test-FlashbacksCommand uv)) {
        Write-Host "- installing uv"
        # in its own PowerShell, as uv's docs run it: its script defines functions
        # (one also called Add-Path) that must not mix with these or your session's
        powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        if ($LASTEXITCODE -ne 0) { Stop-FlashbacksInstall "Installing uv failed (exit code $LASTEXITCODE): see the messages above." }
        Add-FlashbacksSavedPath
        Add-FlashbacksPath $uvDirs
        if (-not (Test-FlashbacksCommand uv)) { Stop-FlashbacksInstall "uv was installed but can't be found. Open a new terminal and run this again." }
    } else {
        Write-Host "- uv is already installed"
    }

    # 2. ffmpeg (Flashbacks also finds a winget install that isn't on PATH yet)
    $wingetFfmpeg = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg*" -ErrorAction SilentlyContinue
    if ((Test-FlashbacksCommand ffmpeg) -or $wingetFfmpeg) {
        Write-Host "- ffmpeg is already installed"
    } elseif (Test-FlashbacksCommand winget) {
        Write-Host "- installing ffmpeg (winget may ask you to accept its terms)"
        winget install --id Gyan.FFmpeg --exact --source winget
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  winget couldn't install ffmpeg (exit code $LASTEXITCODE)." -ForegroundColor Yellow
            Write-Host "  Flashbacks installs anyway; its system check will tell you how to add ffmpeg."
        }
        Add-FlashbacksSavedPath
    } else {
        Write-Host "- ffmpeg not found, and winget isn't available to install it." -ForegroundColor Yellow
        Write-Host "  Download a 'full' build from https://www.gyan.dev/ffmpeg/builds/, unzip it,"
        Write-Host "  and set FFMPEG_DIR to its bin folder. Flashbacks will tell you if it can't find it."
    }

    # 3. Flashbacks (uv also fetches a Python for it if you have none that fits)
    Write-Host "- installing Flashbacks from $Source"
    uv tool install --force "flashbacks @ $Source"
    if ($LASTEXITCODE -ne 0) { Stop-FlashbacksInstall "Installing Flashbacks failed (uv exit code $LASTEXITCODE): see the messages above." }
    $bin = (uv tool dir --bin).Trim()
    if ($env:UV_NO_MODIFY_PATH) {
        Write-Host "- leaving PATH alone (UV_NO_MODIFY_PATH): the command is in $bin"
    } else {
        uv tool update-shell | Out-Null     # saves $bin to your PATH for new terminals
    }
    Add-FlashbacksPath @($bin)
    if (-not (Test-FlashbacksCommand flashbacks)) { Stop-FlashbacksInstall "Flashbacks was installed to $bin but can't be found there." }

    Write-Host ""
    flashbacks check
    Write-Host ""
    Write-Host "Done. Start Flashbacks any time by typing  flashbacks  in a new terminal." -ForegroundColor Green
    if ($env:FLASHBACKS_NO_START) { return }
    Write-Host "Starting it now (close this window, or press Ctrl+C, to stop it)..."
    flashbacks

    } catch {
        if ("$_" -ne "flashbacks-install-stopped") { throw }
    }
}
