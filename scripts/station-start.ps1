<#
.SYNOPSIS
  Stanowisko kursanta RaceCoach – uruchamiane dwuklikiem przez START-Stanowisko.bat.

.DESCRIPTION
  Za pierwszym razem: znajduje Pythona 3.11+ (w razie braku instaluje 3.12 przez winget dla bieżącego
  użytkownika), tworzy .venv, instaluje agenta i pakiety stanowiska (nakładki, głos, ściszanie gry, obsługa
  bazy DD, Custom Shaders Patch - ustalone wersje z oficjalnych źródeł), wykrywa folder gry w bibliotekach Steam i folder Dokumenty\Assetto Corsa (także w OneDrive).
  Potem uruchamia agenta w tym oknie i otwiera http://127.0.0.1:31399/stanowisko – tam za pierwszym
  razem wpisuje się adres IP centrali i token stanowiska (agent zapisuje je lokalnie, token szyfrowany
  dla konta Windows). Kolejne uruchomienia niczego nie pytają.

.EXAMPLE
  .\START-Stanowisko.bat
  .\START-Stanowisko.bat -GameDir "D:\SteamLibrary\steamapps\common\assettocorsa"
#>
param(
    [string]$GameDir = "",
    [string]$Documents = "",
    [ValidateSet("", "off", "auto", "openffboard", "ffbeast")][string]$Hardware = "",
    [string]$DDControl = "",
    [ValidateRange(-1, 100)][int]$MaxStrength = -1,
    [switch]$NoOverlayWindow,
    [switch]$KeepVideo,
    [switch]$OverlaySafe,
    [switch]$OverlayWindow,
    [switch]$OverlayInGame,   # z okresu prób; teraz domyślne
    [ValidateRange(0, 100)][int]$Duck = 25,
    [ValidateSet("", "william", "zofia", "marek", "ava", "andrew", "system")][string]$Voice = "",
    [switch]$Kiosk,
    [switch]$NoBrowser,
    [switch]$Reinstall
)
. (Join-Path $PSScriptRoot "local-common.ps1")
$Host.UI.RawUI.WindowTitle = "RaceCoach - STANOWISKO (Ctrl+C zatrzymuje i przywraca konfigurację AC)"
Set-Location $Root

function Install-Python {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Stop-WithError "Nie znaleziono Pythona 3.11+. Zainstaluj Python 3.12 ze strony python.org (zaznacz 'Add to PATH') i uruchom ponownie."
    }
    Write-Info "Instaluję Python 3.12 (winget, dla bieżącego użytkownika)..."
    & winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    # Nowy PATH bez ponownego otwierania okna.
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
}

function Initialize-Agent([switch]$Force) {
    $stampFile = Join-Path $Root ".venv\racecoach-agent.stamp"
    $stamp = (Get-FileHash (Join-Path $Root "agent\pyproject.toml")).Hash
    if (-not $Force -and (Test-Path $Python) -and (Test-Path $stampFile) -and ((Get-Content $stampFile -Raw).Trim() -eq $stamp)) { return }
    Write-Step "Instalacja agenta stanowiska (jednorazowo, kilka minut)"
    if (-not (Test-Path $Python)) {
        $sys = Find-SystemPython
        if (-not $sys) { Install-Python; $sys = Find-SystemPython }
        if (-not $sys) { Stop-WithError "Python 3.11+ nadal niewidoczny - otwórz nowe okno i uruchom START-Stanowisko.bat ponownie." }
        Write-Info "Tworzę środowisko .venv ($($sys -join ' '))"
        $pyArgs = @($sys | Select-Object -Skip 1) + @("-m", "venv", (Join-Path $Root ".venv"))
        & $sys[0] @pyArgs
        if ($LASTEXITCODE -ne 0) { Stop-WithError "Nie udało się utworzyć .venv" }
    }
    & $Python -m pip install --disable-pip-version-check -q -e "./agent"
    if ($LASTEXITCODE -ne 0) { Stop-WithError "Błąd instalacji agenta (sprawdź połączenie z internetem)." }
    Set-Content -Path $stampFile -Value $stamp -Encoding ASCII
    Write-Ok "Agent zainstalowany"
}

function Initialize-Packages([string]$Game) {
    # Te same pakiety, które instruktor instaluje z panelu: nakładki, głos, ściszanie gry, baza DD i Custom Shaders Patch.
    # Wersje i sumy kontrolne są w agent\racecoach_agent\packages.json. Raz na wersję listy; potem braki pokazuje panel.
    $stampFile = Join-Path $Root ".venv\racecoach-packages.stamp"
    $stamp = (Get-FileHash (Join-Path $Root "agent\racecoach_agent\packages.json")).Hash + "|" + $NoOverlayWindow
    if (-not $Reinstall -and (Test-Path $stampFile) -and ((Get-Content $stampFile -Raw).Trim() -eq $stamp)) { return }
    Write-Step "Pakiety stanowiska (przy pierwszym uruchomieniu do ok. 400 MB z internetu)"
    $packageArgs = @("-m", "racecoach_agent.packages", "--game-dir", $Game)
    if ($NoOverlayWindow) { $packageArgs += "--without-overlay" }
    Push-Location (Join-Path $Root "agent")
    & $Python @packageArgs
    $installed = $LASTEXITCODE -eq 0
    Pop-Location
    if ($installed) { Set-Content -Path $stampFile -Value $stamp -Encoding ASCII; Write-Ok "Pakiety stanowiska gotowe" }
    else { Write-Warn "Nie wszystko się zainstalowało. Stanowisko i tak wystartuje - resztę doinstaluje instruktor z panelu (Przygotuj stanowisko)." }
}

Initialize-Agent -Force:$Reinstall

Write-Step "Assetto Corsa na tym komputerze"
$config = Read-LocalConfig
$GameDir = Resolve-GameDir $GameDir $config
$Documents = Resolve-Documents $Documents $config
Set-ConfigValue $config "gameDir" $GameDir
Set-ConfigValue $config "documents" $Documents
if ($DDControl) { Set-ConfigValue $config "ddcontrol" $DDControl }
elseif (-not ($config.PSObject.Properties["ddcontrol"] -and $config.ddcontrol)) {
    # Ustawienia bazy DD w panelu: projekt wheel-control obok folderu racecoach albo w C:\sim_soft.
    $found = @((Join-Path $Root "..\wheel-control"), "C:\sim_soft\wheel-control") |
        Where-Object { Test-Path (Join-Path $_ "ddcontrol\core.py") } | Select-Object -First 1
    if ($found) { Set-ConfigValue $config "ddcontrol" (Resolve-Path $found).Path }
}
if ($Hardware) { Set-ConfigValue $config "hardware" $Hardware }
elseif ($config.PSObject.Properties["ddcontrol"] -and $config.ddcontrol -and -not ($config.PSObject.Properties["hardware"] -and $config.hardware)) {
    Set-ConfigValue $config "hardware" "auto"
}
if ($MaxStrength -ge 0) { Set-ConfigValue $config "maxStrength" $MaxStrength }
Save-LocalConfig $config
Initialize-Packages $GameDir
Write-Ok "Gra:       $GameDir"
Write-Ok "Dokumenty: $Documents"
if (-not (Get-Process steam -ErrorAction SilentlyContinue)) { Write-Warn "Steam nie jest uruchomiony - włącz go przed startem sesji (AC wymaga Steam)." }
if (Get-Process acs -ErrorAction SilentlyContinue) { Write-Warn "Assetto Corsa jest włączone - zamknij grę; sesję uruchamia agent." }

$agentArgs = @("-m", "racecoach_agent", "--game-dir", $GameDir, "--documents", $Documents)
if (-not $NoBrowser) { $agentArgs += "--screen" }
if ($NoOverlayWindow) { $agentArgs += "--no-overlay-window" }
if ($Kiosk) { $agentArgs += "--kiosk" }
if ($KeepVideo) { $agentArgs += "--keep-video" }
if ($OverlaySafe) { $agentArgs += "--overlay-safe" }
if ($OverlayWindow) { $agentArgs += "--overlay-window" }
$agentArgs += @("--duck", "$Duck")
if ($Voice) { Set-ConfigValue $config "voice" $Voice; Save-LocalConfig $config }
if ($config.PSObject.Properties["voice"] -and $config.voice) { $agentArgs += @("--voice", $config.voice) }
if ($config.PSObject.Properties["hardware"] -and $config.hardware -and $config.hardware -ne "off") {
    if (-not ($config.PSObject.Properties["ddcontrol"] -and $config.ddcontrol)) { Stop-WithError "Baza DD wymaga -DDControl ze ścieżką do wheel-control." }
    $strength = 25
    if ($config.PSObject.Properties["maxStrength"]) { $strength = [int]$config.maxStrength }
    Write-Ok "Baza DD:   $($config.hardware), limit mocy $strength% (zmiana: -MaxStrength). DD Control może działać obok."
    $agentArgs += @("--hardware", $config.hardware, "--ddcontrol", $config.ddcontrol, "--max-strength", "$strength")
}

Write-Host ""
Write-Host "==================== Stanowisko RaceCoach ====================" -ForegroundColor Green
Write-Host "  Ekran stanowiska: http://127.0.0.1:31399/stanowisko"
Write-Host "  Pierwsze uruchomienie: wpisz tam adres IP centrali i token stanowiska."
Write-Host "  Zatrzymanie: Ctrl+C w tym oknie (nie krzyżykiem - agent przywraca konfigurację AC)."
Write-Host "==============================================================" -ForegroundColor Green
# Kod 75: agent pobrał z centrali nową wersję (przycisk w panelu instruktora) – uruchamiamy ją w tym samym oknie.
$env:RACECOACH_SUPERVISED = "1"
while ($true) {
    & $Python @agentArgs
    if ($LASTEXITCODE -ne 75) { break }
    Write-Host "Nowa wersja agenta - uruchamiam ponownie..." -ForegroundColor Green
    Initialize-Agent
    $agentArgs = @($agentArgs | Where-Object { $_ -ne "--screen" })
}
Write-Host "Agent zatrzymany. Możesz zamknąć to okno." -ForegroundColor Yellow
