<#
  United Document Library and Pilot EFB on this computer, as one system.

    .\demo.ps1 setup     One time: Python environments, packages, the Pilot EFB accounts and its build
    .\demo.ps1 reset     Fresh demo data: UDL's sample manuals and forms, and an empty Pilot EFB with no key
    .\demo.ps1 start     Starts everything and opens the front page, where you choose UDL or Pilot EFB
    .\demo.ps1 status    What is running
    .\demo.ps1 stop      Stops everything; the data stays

  start -Lan also lets laptops on the same network open the front page; -NoBrowser does not open it here.
  Logs are in %LOCALAPPDATA%\UDL-EFB-Integrated\logs. README.md has the whole demo.
#>
param(
  [Parameter(Position = 0)][ValidateSet("setup", "reset", "start", "status", "stop")][string]$Command = "status",
  [switch]$Lan,
  [switch]$NoBrowser,
  [securestring]$EfbPassword,
  [int]$HomePort = 5170,
  [int]$EfbWebPort = 5173,
  [int]$UdlWebPort = 5174,
  [int]$UdlApiPort = 8000,
  [int]$EfbApiPort = 8001
)
$ErrorActionPreference = "Stop"

$Root = $PSScriptRoot
$Udl = Join-Path $Root "udl"
$Efb = Join-Path $Root "efb"
$State = Join-Path $env:LOCALAPPDATA "UDL-EFB-Integrated"
$Logs = Join-Path $State "logs"
$PidFile = Join-Path $State "services.json"
$UdlPython = Join-Path $Udl "backend\.venv\Scripts\python.exe"
$EfbPython = Join-Path $Efb "backend\.venv\Scripts\python.exe"
$DbContainer = "udl-efb-integrated-db"

# Every variable either back end reads. Each service is started with only its own; the session gets
# its values back at the end, so nothing leaks into it or from one app into the other.
$Managed = @(
  "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST", "POSTGRES_PORT", "DATABASE_URL",
  "MEDIA_ROOT", "OUTBOX_ROOT", "DJANGO_ALLOWED_HOSTS", "UDL_SAMPLE_PASSWORD", "UDL_DEMO_INVITE_CODE",
  "UDL_SUPER_ADMIN_USERNAME", "UDL_SUPER_ADMIN_PASSWORD", "UDL_EFB_TOKEN", "UDL_BASE_URL", "UDL_INTEGRATION_ENABLED",
  "UDL_POLL_INTERVAL", "UDL_EFB_HANDOFF_SECRET", "EFB_ANNOTATION_SYNC_ENABLED", "EFB_DEVICE_AUDIT_ENABLED",
  "EFB_DEMO_PASSWORD", "UDL_API_TARGET", "API_PROXY_TARGET", "VITE_AUTH_MODE", "VITE_DATA_SOURCE", "PYTHONUNBUFFERED"
)
$Saved = @{}
foreach ($name in $Managed) { $Saved[$name] = [Environment]::GetEnvironmentVariable($name, "Process") }

function Use-Environment([hashtable]$Values) {
  foreach ($name in $Managed) { [Environment]::SetEnvironmentVariable($name, $null, "Process") }
  foreach ($name in $Values.Keys) { [Environment]::SetEnvironmentVariable($name, [string]$Values[$name], "Process") }
}

function Restore-Environment {
  foreach ($name in $Managed) { [Environment]::SetEnvironmentVariable($name, $Saved[$name], "Process") }
}

function Get-UdlEnvironment([string]$Secret = "", [string]$AllowedHosts = "localhost,127.0.0.1") {
  # The database, sample passwords and demo access come from udl\backend\.env.
  @{
    MEDIA_ROOT = Join-Path $State "udl-media"
    OUTBOX_ROOT = Join-Path $State "outbox"
    DJANGO_ALLOWED_HOSTS = $AllowedHosts
    UDL_EFB_HANDOFF_SECRET = $Secret
    PYTHONUNBUFFERED = "1"
  }
}

function Get-EfbEnvironment([string]$Secret = "") {
  # No UDL_EFB_TOKEN: Pilot EFB uses the key UDL sends it. No POSTGRES_*: it keeps its own SQLite file.
  @{
    UDL_INTEGRATION_ENABLED = "1"
    UDL_BASE_URL = "http://127.0.0.1:$UdlApiPort"
    UDL_POLL_INTERVAL = "30"
    UDL_EFB_HANDOFF_SECRET = $Secret
    EFB_ANNOTATION_SYNC_ENABLED = "1"
    EFB_DEVICE_AUDIT_ENABLED = "1"
    PYTHONUNBUFFERED = "1"
  }
}

function Invoke-Step([string]$What, [scriptblock]$Run) {
  $ErrorActionPreference = "Continue"   # native tools write progress to stderr; failures are caught by exit code
  Write-Host "- $What"
  $global:LASTEXITCODE = 0
  $said = & $Run 2>&1
  if ($LASTEXITCODE) {
    $said | ForEach-Object { Write-Host "    $_" }
    throw "Stopped: '$What' failed. The lines above say why."
  }
}

function Assert-Docker {
  $ErrorActionPreference = "Continue"
  docker info *> $null
  if ($LASTEXITCODE) { throw "Docker is not running. Start Docker Desktop, wait until it says it is running, then try again." }
}

function Start-Database {
  Assert-Docker
  Invoke-Step "Starting UDL's database (container $DbContainer)" { docker compose -f (Join-Path $Root "compose.yaml") up -d --wait }
}

function Get-Running {
  $running = @{}
  if (Test-Path $PidFile) {
    $saved = Get-Content $PidFile -Raw | ConvertFrom-Json
    foreach ($entry in $saved.PSObject.Properties) {
      if (Get-Process -Id $entry.Value -ErrorAction SilentlyContinue) { $running[$entry.Name] = [int]$entry.Value }
    }
  }
  $running
}

function Test-Url([string]$Url) {
  try {
    $null = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
    return $true
  } catch [System.Net.WebException] {
    return [bool]$_.Exception.Response   # an HTTP error still means the server answers
  } catch {
    return $false
  }
}

function Get-PortOwner([int]$Port) {
  $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($listener) {
    $process = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
    return "$($process.ProcessName) (process $($listener.OwningProcess))"
  }
  return $null
}

function Get-LanAddress {
  $ip = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.PrefixOrigin -in "Dhcp", "Manual" } |
    Sort-Object InterfaceMetric | Select-Object -First 1 -ExpandProperty IPAddress
  if (-not $ip) { throw "No network address found. Connect to Wi-Fi or the phone hotspot first." }
  $ip
}

function Find-Python {
  foreach ($candidate in @(@("py", "-3.11"), @("py", "-3.12"), @("py", "-3.13"), @("python"))) {
    $exe = $candidate[0]
    $rest = @($candidate | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    $version = & $exe @rest -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $version -and [version]$version -ge [version]"3.11") { return , $candidate }
  }
  throw "Python 3.11 or newer is needed. Install it from python.org, then run setup again."
}

function Start-DemoService([string]$Name, [string]$File, [string[]]$Arguments, [string]$Directory, [hashtable]$Values) {
  Use-Environment $Values
  $quoted = $Arguments | ForEach-Object { if ($_ -match "\s") { '"' + $_ + '"' } else { $_ } }
  $process = Start-Process -FilePath $File -ArgumentList $quoted -WorkingDirectory $Directory -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $Logs "$Name.log") -RedirectStandardError (Join-Path $Logs "$Name.errors.log")
  $process.Id
}

function Stop-Everything {
  foreach ($entry in (Get-Running).GetEnumerator()) {
    $ErrorActionPreference = "Continue"
    taskkill /PID $entry.Value /T /F *> $null
    Write-Host "- Stopped $($entry.Key)"
  }
  Remove-Item $PidFile -ErrorAction SilentlyContinue
}

try {
  New-Item -ItemType Directory -Force -Path $Logs | Out-Null
  switch ($Command) {
    "setup" {
      $python = Find-Python
      $exe = $python[0]
      $rest = @($python | Select-Object -Skip 1)
      foreach ($app in @(@{ Name = "UDL"; Path = $Udl }, @{ Name = "Pilot EFB"; Path = $Efb })) {
        $backend = Join-Path $app.Path "backend"
        $venvPython = Join-Path $backend ".venv\Scripts\python.exe"
        if (-not (Test-Path $venvPython)) {
          Invoke-Step "$($app.Name): creating its Python environment" { & $exe @rest -m venv (Join-Path $backend ".venv") }
        }
        Invoke-Step "$($app.Name): installing its Python packages" {
          & $venvPython -m pip install --quiet --disable-pip-version-check -r (Join-Path $backend "requirements.txt")
        }
        if (-not (Test-Path (Join-Path $app.Path "frontend\node_modules"))) {
          Invoke-Step "$($app.Name): installing its web packages" { Push-Location (Join-Path $app.Path "frontend"); try { npm ci --no-audit --no-fund --loglevel=error } finally { Pop-Location } }
        }
      }
      $udlEnv = Join-Path $Udl "backend\.env"
      if (-not (Test-Path $udlEnv)) {
        Write-Host "- UDL: writing its settings (demo values only)"
        @(
          "# United Document Library, integrated demo copy. Local only (Git ignores this file). Demo values only.",
          "DJANGO_DEBUG=1", "DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1",
          "POSTGRES_DB=udl", "POSTGRES_USER=udl", "POSTGRES_PASSWORD=udl", "POSTGRES_HOST=127.0.0.1", "POSTGRES_PORT=5434",
          "UDL_SAMPLE_PASSWORD=pass-udl-dev", "UDL_DEMO_INVITE_CODE=UDL-DEMO-2026",
          "UDL_SUPER_ADMIN_USERNAME=super.admin", "UDL_SUPER_ADMIN_PASSWORD=udl-demo-2026", "UDL_SSI_DOWNLOADS_OFF=1"
        ) | Set-Content -Path $udlEnv -Encoding ascii
      }
      if (-not (Test-Path (Join-Path $Efb "backend\auth_data\demo_accounts.json"))) {
        if (-not $EfbPassword) {
          $EfbPassword = Read-Host "Choose the password for the Pilot EFB accounts P-100, P-200, M-001 and A-001" -AsSecureString
        }
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($EfbPassword))
        Use-Environment @{ EFB_DEMO_PASSWORD = $plain }   # read once by generate_demo_accounts.py, cleared at the end
        $plain = $null
        Invoke-Step "Pilot EFB: creating its four accounts" { Push-Location (Join-Path $Efb "backend"); try { & $EfbPython generate_demo_accounts.py } finally { Pop-Location } }
      }
      Use-Environment @{ VITE_AUTH_MODE = "api"; VITE_DATA_SOURCE = "api" }
      Invoke-Step "Pilot EFB: building the pilot app (about a minute)" { Push-Location (Join-Path $Efb "frontend"); try { npm run build } finally { Pop-Location } }
      $frontPage = Join-Path $Root "home"
      if (-not (Test-Path (Join-Path $frontPage "node_modules"))) {
        Invoke-Step "Front page: installing its web packages" { Push-Location $frontPage; try { npm ci --no-audit --no-fund --loglevel=error } finally { Pop-Location } }
      }
      Invoke-Step "Front page: building it" { Push-Location $frontPage; try { npm run build } finally { Pop-Location } }
      Write-Host ""
      Write-Host "Setup is done. Next: .\demo.ps1 reset, then .\demo.ps1 start"
    }

    "reset" {
      if ((Get-Running).Count) { throw "The demo is running. Stop it first with .\demo.ps1 stop, then reset." }
      Start-Database
      Invoke-Step "Emptying UDL's database" {
        docker exec $DbContainer psql -q -U udl -d postgres -c "DROP DATABASE IF EXISTS udl WITH (FORCE);" -c "CREATE DATABASE udl;"
      }
      foreach ($folder in (Join-Path $State "udl-media"), (Join-Path $State "outbox")) {
        Remove-Item -Recurse -Force $folder -ErrorAction SilentlyContinue
      }
      Use-Environment (Get-UdlEnvironment)
      Push-Location (Join-Path $Udl "backend")
      try {
        Invoke-Step "UDL: creating the tables" { & $UdlPython manage.py migrate --noinput }
        Invoke-Step "UDL: loading the sample manuals (about a minute)" { & $UdlPython manage.py load_samples }
        Invoke-Step "UDL: adding the two sample forms" { & $UdlPython manage.py seed_sample_forms }
        Invoke-Step "UDL: creating the super admin" { & $UdlPython manage.py ensure_super_admin --set-password }
      } finally { Pop-Location }
      Use-Environment (Get-EfbEnvironment)
      Push-Location (Join-Path $Efb "backend")
      try {
        Remove-Item -Force -ErrorAction SilentlyContinue "db.sqlite3", "db.sqlite3-journal", "db.sqlite3-wal", "db.sqlite3-shm"
        Remove-Item -Recurse -Force "udl_store" -ErrorAction SilentlyContinue
        Invoke-Step "Pilot EFB: creating an empty library, with no key yet" { & $EfbPython manage.py migrate --noinput }
      } finally { Pop-Location }
      Write-Host ""
      Write-Host "Demo data is ready. Pilot EFB is empty until United Document Library sends it a key."
      Write-Host "Next: .\demo.ps1 start"
    }

    "start" {
      $missing = @($UdlPython, $EfbPython, (Join-Path $Udl "frontend\node_modules"), (Join-Path $Efb "frontend\node_modules"),
        (Join-Path $Efb "frontend\dist\index.html"), (Join-Path $Efb "backend\auth_data\demo_accounts.json"),
        (Join-Path $Root "home\dist\index.html")) | Where-Object { -not (Test-Path $_) }
      if ($missing) { throw "Setup is not finished (missing $($missing -join ', ')). Run .\demo.ps1 setup first." }
      if (-not (Test-Path (Join-Path $Efb "backend\db.sqlite3"))) { throw "There is no demo data yet. Run .\demo.ps1 reset first." }
      if ((Get-Running).Count) { throw "The demo is already running. .\demo.ps1 status shows it; .\demo.ps1 stop stops it." }
      $ports = [ordered]@{ "front page" = $HomePort; "Pilot EFB" = $EfbWebPort; "United Document Library" = $UdlWebPort; "UDL back end" = $UdlApiPort; "Pilot EFB back end" = $EfbApiPort }
      foreach ($entry in $ports.GetEnumerator()) {
        $owner = Get-PortOwner $entry.Value
        if ($owner) { throw "Port $($entry.Value), for the $($entry.Key), is in use by $owner. Close that program (Ctrl+C in its window), then start again." }
      }
      Start-Database

      # A new pairing secret for every start: both back ends get it, it is never written to disk.
      $bytes = New-Object byte[] 32
      [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
      $secret = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")

      $bind = "127.0.0.1"
      $hosts = "localhost,127.0.0.1"
      $address = "localhost"
      if ($Lan) {
        $address = Get-LanAddress
        $bind = "0.0.0.0"
        $hosts = "localhost,127.0.0.1,$address"
      }
      $node = (Get-Command node).Source
      $started = [ordered]@{}
      Write-Host "- Starting the six services"
      $started["udl-api"] = Start-DemoService "udl-api" $UdlPython @("manage.py", "runserver", "127.0.0.1:$UdlApiPort", "--noreload") (Join-Path $Udl "backend") (Get-UdlEnvironment $secret $hosts)
      $started["efb-api"] = Start-DemoService "efb-api" $EfbPython @("manage.py", "runserver", "127.0.0.1:$EfbApiPort", "--noreload") (Join-Path $Efb "backend") (Get-EfbEnvironment $secret)
      $started["efb-sync"] = Start-DemoService "efb-sync" $EfbPython @("-u", "manage.py", "udl_sync", "--loop") (Join-Path $Efb "backend") (Get-EfbEnvironment $secret)
      $started["udl-web"] = Start-DemoService "udl-web" $node @("node_modules\vite\bin\vite.js", "--host", $bind, "--port", "$UdlWebPort", "--strictPort") (Join-Path $Udl "frontend") @{ UDL_API_TARGET = "http://127.0.0.1:$UdlApiPort" }
      $started["efb-web"] = Start-DemoService "efb-web" $node @("node_modules\vite\bin\vite.js", "preview", "--host", $bind, "--port", "$EfbWebPort", "--strictPort") (Join-Path $Efb "frontend") @{ API_PROXY_TARGET = "http://127.0.0.1:$EfbApiPort" }
      $started["home"] = Start-DemoService "home" $EfbPython @("-m", "http.server", "$HomePort", "--bind", $bind) (Join-Path $Root "home\dist") @{}
      $started | ConvertTo-Json | Set-Content -Path $PidFile -Encoding ascii

      $checks = [ordered]@{
        "UDL back end" = "http://127.0.0.1:$UdlApiPort/api/auth/me/"
        "Pilot EFB back end" = "http://127.0.0.1:$EfbApiPort/api/health/"
        "United Document Library" = "http://127.0.0.1:$UdlWebPort/"
        "Pilot EFB" = "http://127.0.0.1:$EfbWebPort/"
        "front page" = "http://127.0.0.1:$HomePort/"
      }
      foreach ($entry in $checks.GetEnumerator()) {
        $deadline = (Get-Date).AddSeconds(60)
        while (-not (Test-Url $entry.Value)) {
          if ((Get-Date) -gt $deadline) { throw "The $($entry.Key) did not start. Its log is in $Logs. Stop with .\demo.ps1 stop." }
          Start-Sleep -Milliseconds 500
        }
        Write-Host "  ok  $($entry.Key)"
      }
      if (-not (Get-Running).Contains("efb-sync")) { throw "Pilot EFB's polling stopped. Its log: $(Join-Path $Logs 'efb-sync.errors.log')" }
      Write-Host "  ok  Pilot EFB polling: it waits for the key from United Document Library"

      $query = ""
      if ($UdlWebPort -ne 5174 -or $EfbWebPort -ne 5173) { $query = "?udl=$UdlWebPort&efb=$EfbWebPort" }
      $front = "http://${address}:$HomePort/$query"
      Write-Host ""
      Write-Host "Everything is running. Front page: $front"
      if ($Lan) { Write-Host "Other laptops on this network open the same address. If Windows asks whether Python and Node may use the network, choose Allow (private networks)." }
      if (-not $NoBrowser) { Start-Process $front }
    }

    "status" {
      $running = Get-Running
      $services = [ordered]@{
        "home" = "http://127.0.0.1:$HomePort/"
        "udl-web" = "http://127.0.0.1:$UdlWebPort/"
        "efb-web" = "http://127.0.0.1:$EfbWebPort/"
        "udl-api" = "http://127.0.0.1:$UdlApiPort/api/auth/me/"
        "efb-api" = "http://127.0.0.1:$EfbApiPort/api/health/"
        "efb-sync" = ""
      }
      foreach ($entry in $services.GetEnumerator()) {
        $state = "stopped"
        if ($running.Contains($entry.Key)) {
          $state = "running (process $($running[$entry.Key]))"
          if ($entry.Value -and -not (Test-Url $entry.Value)) { $state += ", not answering yet" }
        }
        Write-Host ("{0,-9} {1}" -f $entry.Key, $state)
      }
      Write-Host "Logs: $Logs"
    }

    "stop" {
      Stop-Everything
      if (Get-Command docker -ErrorAction SilentlyContinue) {
        $ErrorActionPreference = "Continue"
        docker compose -f (Join-Path $Root "compose.yaml") stop *> $null
        Write-Host "- Stopped UDL's database (its data stays)"
      }
      Write-Host "Stopped."
    }
  }
} finally {
  Restore-Environment
}
