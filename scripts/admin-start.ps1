<#
.SYNOPSIS
  Centrala RaceCoach (panel instruktora) dla sieci lokalnej – uruchamiana przez START-Admin.bat.

.DESCRIPTION
  Za pierwszym razem instaluje zależności i buduje panel. Centrala nasłuchuje na 0.0.0.0, więc
  stanowiska w sieci łączą się z http://<IP-tego-komputera>:<port>. Na czas działania otwiera w zaporze
  Windows port panelu (TCP, profil prywatny; jedno potwierdzenie UAC), razem z portami
  i programem serwera gry sesji grupowych (9600 i 8081), który włącza się w panelu: Stanowiska, Pakiety
  i serwer. Reguły znikają przy Ctrl+C, zamknięciu okna i zwykłym wyjściu; po awaryjnym zabiciu
  procesu są usuwane przy następnym starcie.

.EXAMPLE
  .\START-Admin.bat
  .\START-Admin.bat -AcServer "C:\RaceCoachServer" -AcServerHost 192.168.50.26
#>
param(
    [int]$Port = 8000,
    [string]$AcServer = "",
    [string]$AcServerHost = "",
    [switch]$NoAcServer,
    [switch]$NoBrowser,
    [switch]$NoFirewall,
    [switch]$Rebuild
)
. (Join-Path $PSScriptRoot "local-common.ps1")
$Host.UI.RawUI.WindowTitle = "RaceCoach - CENTRALA (Ctrl+C zatrzymuje)"
Set-Location $Root

Initialize-RaceCoach
Build-Panel -Force:$Rebuild
$config = Read-LocalConfig
$baseUrl = "http://127.0.0.1:$Port"
if (Test-Server $baseUrl) { Stop-WithError "Na porcie $Port już działa centrala RaceCoach (inne okno?). Zamknij ją albo użyj -Port 8002." }

# ---------- serwer AC sesji grupowych (opcjonalnie) ----------
if ($NoAcServer) { Set-ConfigValue $config "acServer" ""; Save-LocalConfig $config }
if (-not $AcServer -and -not $NoAcServer -and $config.PSObject.Properties["acServer"]) { $AcServer = $config.acServer }
$serverPorts = @()
if (-not $AcServerHost -and $config.PSObject.Properties["acServerHost"]) { $AcServerHost = $config.acServerHost }
if ($AcServer) {
    Write-Step "Serwer AC do sesji grupowych"
    $AcServer = (Resolve-Path -LiteralPath $AcServer -ErrorAction SilentlyContinue).Path
    if (-not $AcServer) { Stop-WithError "Nie ma folderu serwera podanego w -AcServer (skopiuj folder 'server' z instalacji AC)." }
    $exe = @("AssettoServer.exe", "acServer.exe") | ForEach-Object { Join-Path $AcServer $_ } | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $exe) { Stop-WithError "W $AcServer nie ma AssettoServer.exe ani acServer.exe." }
    $serverCfg = Join-Path $AcServer "cfg\server_cfg.ini"
    if (-not (Test-Path -LiteralPath $serverCfg)) { Stop-WithError "W $AcServer brakuje cfg\server_cfg.ini." }
    if (-not $AcServerHost) {
        $lan = Get-NetIPConfiguration -ErrorAction SilentlyContinue | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1
        if ($lan) { $AcServerHost = @($lan.IPv4Address)[0].IPAddress }
        if (-not $AcServerHost) { Stop-WithError "Nie wykryto adresu IP w sieci lokalnej - podaj go: -AcServerHost 192.168.x.x" }
    }
    $env:RACECOACH_SERVER_DIR = $AcServer
    $env:RACECOACH_SERVER_EXECUTABLE = $exe
    $env:RACECOACH_SERVER_HOST = $AcServerHost
    if (-not $env:RACECOACH_SERVER_PORT) { $env:RACECOACH_SERVER_PORT = "9600" }
    $httpPort = 8081
    $match = Select-String -LiteralPath $serverCfg -Pattern "^\s*HTTP_PORT\s*=\s*(\d+)" | Select-Object -First 1
    if ($match) { $httpPort = [int]$match.Matches[0].Groups[1].Value }
    $serverPorts = @("TCP:$($env:RACECOACH_SERVER_PORT),$httpPort", "UDP:$($env:RACECOACH_SERVER_PORT)")
    Set-ConfigValue $config "acServer" $AcServer
    Set-ConfigValue $config "acServerHost" $AcServerHost
    Save-LocalConfig $config
    if ((Split-Path $exe -Leaf) -ieq "AssettoServer.exe") { Write-Ok "AssettoServer: $exe (deszcz CSP w sesjach grupowych)" }
    else { Write-Ok "acServer Kunos: $exe (sesje grupowe tylko na sucho; deszcz wymaga AssettoServer)" }
    Write-Ok "Adres dla stanowisk: ${AcServerHost}:$($env:RACECOACH_SERVER_PORT)"
} else {
    # Porty serwera gry otwierają się od razu, żeby AssettoServer dało się włączyć później z panelu bez drugiego okna UAC.
    $serverVersion = (Get-Content (Join-Path $Root "agent\racecoach_agent\packages.json") -Raw -Encoding UTF8 | ConvertFrom-Json).assettoserver.version
    $serverPorts = @("TCP:9600,8081", "UDP:9600")
    foreach ($folder in @("nowy", $serverVersion)) { $serverPorts += "APP:" + (Join-Path $LiveDir "assettoserver\$folder\AssettoServer.exe") }
}

# ---------- zapora: porty tylko na czas działania centrali ----------
if (-not $NoFirewall) {
    Write-Step "Zapora Windows (potwierdź okno UAC)"
    $spec = (@("TCP:$Port") + $serverPorts) -join ";"
    $guard = Join-Path $PSScriptRoot "firewall-guard.ps1"
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -WindowStyle Hidden -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$guard`"", "-WatchPid", "$PID", "-Spec", "`"$spec`"") | Out-Null
        $opened = $false
        for ($i = 0; $i -lt 20 -and -not $opened; $i++) {
            Start-Sleep -Milliseconds 500
            $opened = [bool](Get-NetFirewallRule -DisplayName "RaceCoach (tymczasowa, PID $PID)*" -ErrorAction SilentlyContinue)
        }
        if ($opened) { Write-Ok "Otwarte na czas pracy centrali: $($spec -replace ';', ', ') (sieć prywatna)" }
        else { Write-Warn "Nie potwierdzono reguły zapory - stanowiska mogą się nie połączyć (sprawdź profil sieci: prywatna)." }
    } catch {
        Write-Warn "Bez zgody UAC port $Port pozostaje zamknięty w zaporze - inne komputery nie połączą się z centralą."
    }
}

# ---------- centrala ----------
Write-Step "Centrala (panel instruktora)"
$central = Start-Process -FilePath $Python -ArgumentList @("-m", "racecoach", "--host", "0.0.0.0", "--port", "$Port") -NoNewWindow -PassThru
try {
    if (-not (Wait-Server $baseUrl 60 $central)) {
        if ($central.HasExited) {
            if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
                Stop-WithError "Port $Port jest zajęty przez inny program. Uruchom z innym portem, np. START-Admin.bat -Port 8002."
            }
            Stop-WithError "Centrala nie wystartowała. Najczęściej działa już druga centrala na tych samych danych - zamknij jej okno (Ctrl+C) i spróbuj ponownie. Dokładna przyczyna jest w ostatnich liniach powyżej."
        }
        Stop-WithError "Centrala nie odpowiada po 60 s - sprawdź komunikaty powyżej."
    }
    # Dane startowe tylko do wyświetlenia. Hasło można zmienić w panelu, więc logowanie nim nie może być warunkiem startu.
    $bootstrap = Join-Path $LiveDir "bootstrap.json"
    $panel = $null
    if (Test-Path $bootstrap) {
        $panel = Get-Content $bootstrap -Raw -Encoding UTF8 | ConvertFrom-Json
        $login = @{ email = $panel.email; password = $panel.password } | ConvertTo-Json
        try { Invoke-RestMethod -Uri "$baseUrl/api/auth/login" -Method Post -Body $login -ContentType "application/json" | Out-Null }
        catch { $panel = $null }
    }
    $addresses = @(Get-NetIPConfiguration -ErrorAction SilentlyContinue | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } |
        ForEach-Object { @($_.IPv4Address)[0].IPAddress })
    if (-not $NoBrowser) { Start-Process $baseUrl }
    Write-Host ""
    Write-Host "==================== Centrala RaceCoach działa ====================" -ForegroundColor Green
    Write-Host "  Panel na tym komputerze:  $baseUrl"
    foreach ($ip in $addresses) { Write-Host "  Adres dla stanowisk:      $ip   (wpisz go w START-Stanowisko)" }
    if ($panel) {
        Write-Host "  Login:  $($panel.email)"
        Write-Host "  Hasło:  $($panel.password)   (zmienisz je w panelu: Moje konto)"
    } else { Write-Host "  Logowanie: konto i hasło ustawione w panelu" }
    Write-Host ""
    Write-Host "  Stanowiska -> Zarejestruj agenta: token dla każdego komputera kursanta."
    Write-Host "  To okno musi pozostać otwarte. Zatrzymanie: Ctrl+C (port w zaporze zamknie się sam)."
    Write-Host "====================================================================" -ForegroundColor Green
    while (-not $central.WaitForExit(500)) { }
}
finally {
    if (-not $central.HasExited) { Stop-Process -Id $central.Id -ErrorAction SilentlyContinue }
    Write-Host "Centrala zatrzymana." -ForegroundColor Yellow
}
