<#
.SYNOPSIS
  Tymczasowe reguły zapory Windows dla centrali RaceCoach (uruchamiany z uprawnieniami administratora).

.DESCRIPTION
  Uruchamiany przez admin-start.ps1 jednym potwierdzeniem UAC, w ukrytym oknie:
  1. usuwa reguły RaceCoach pozostawione przez centralę, która już nie działa (awaryjne zamknięcie),
  2. otwiera porty z -Spec w profilu prywatnym,
  3. czeka, aż proces okna centrali (-WatchPid) się zakończy – Ctrl+C, zamknięcie okna krzyżykiem,
     normalne wyjście albo zabicie procesu – i usuwa swoje reguły.
  Nazwa reguły zawiera PID okna centrali, więc dwie centrale nie usuwają sobie nawzajem reguł.

.PARAMETER Spec
  Porty i programy, np. "TCP:8000;TCP:9600,8081;UDP:9600;APP:C:\RaceCoach\AssettoServer.exe".
#>
param(
    [Parameter(Mandatory = $true)][int]$WatchPid,
    [Parameter(Mandatory = $true)][string]$Spec
)
$ErrorActionPreference = "Stop"
$prefix = "RaceCoach (tymczasowa"

# 1. Reguły po centrali, której okno już nie istnieje.
foreach ($rule in @(Get-NetFirewallRule -DisplayName "$prefix*" -ErrorAction SilentlyContinue)) {
    if ($rule.DisplayName -match "PID (\d+)\)") {
        if (-not (Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue)) {
            Remove-NetFirewallRule -Name $rule.Name -ErrorAction SilentlyContinue
        }
    }
}

# 2. Reguły tej centrali.
$created = @()
try {
    foreach ($part in $Spec.Split(";", [System.StringSplitOptions]::RemoveEmptyEntries)) {
        $protocol, $ports = $part.Split(":", 2)
        if ($protocol -eq "APP") {
            # Program serwera gry: bez własnej reguły Windows pokazałby przy pierwszym starcie osobne pytanie na ekranie centrali.
            $name = "$prefix, PID $WatchPid) $(Split-Path (Split-Path $ports) -Leaf) $(Split-Path $ports -Leaf)"
            Remove-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
            $rule = New-NetFirewallRule -DisplayName $name -Description "Otwierana na czas działania centrali RaceCoach (START-Admin.bat)" `
                -Direction Inbound -Program $ports -Profile Private -Action Allow
            $created += $rule.Name
            continue
        }
        $name = "$prefix, PID $WatchPid) $protocol $ports"
        Remove-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
        $rule = New-NetFirewallRule -DisplayName $name -Description "Otwierana na czas działania centrali RaceCoach (START-Admin.bat)" `
            -Direction Inbound -Protocol $protocol -LocalPort ($ports.Split(",") | ForEach-Object { [int]$_ }) `
            -Profile Private -Action Allow
        $created += $rule.Name
    }
    # 3. Czekamy na koniec okna centrali.
    while (Get-Process -Id $WatchPid -ErrorAction SilentlyContinue) {
        Start-Sleep -Seconds 1
    }
}
finally {
    foreach ($name in $created) { Remove-NetFirewallRule -Name $name -ErrorAction SilentlyContinue }
}
