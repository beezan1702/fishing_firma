$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$(Split-Path -Leaf $Program) exited with code $LASTEXITCODE."
    }
}

function Install-Archive {
    param([string]$Name, [string]$Url, [string]$Sha256, [string]$Destination)
    $ready = Join-Path $Destination '.ready'
    if (Test-Path -LiteralPath $ready) { return }

    $archive = Join-Path '.local' "$Name.zip"
    if (!(Test-Path -LiteralPath $archive) -or (Get-FileHash -LiteralPath $archive).Hash -ne $Sha256) {
        Write-Host "Downloading $Name..."
        $download = "$archive.part"
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $download
        if ((Get-FileHash -LiteralPath $download).Hash -ne $Sha256) {
            throw "The downloaded $Name archive does not match its SHA-256 checksum."
        }
        Move-Item -LiteralPath $download -Destination $archive -Force
    }
    Write-Host "Extracting $Name..."
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    Invoke-Checked 'tar.exe' @('-xf', $archive, '-C', $Destination)
    New-Item -ItemType File -Path $ready -Force | Out-Null
}

function New-Secret {
    $bytes = New-Object byte[] 24
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    return [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
}

function Get-FreePort {
    param([int]$Preferred)
    foreach ($port in @($Preferred, 0)) {
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
        try {
            $listener.Start()
            return $listener.LocalEndpoint.Port
        } catch [Net.Sockets.SocketException] {
            if ($port -eq 0) { throw }
        } finally {
            $listener.Stop()
        }
    }
}

function Install-VisualCppRuntime {
    $runtime = Join-Path $env:SystemRoot 'System32'
    if ((Test-Path -LiteralPath "$runtime/msvcp140.dll") -and (Test-Path -LiteralPath "$runtime/vcruntime140.dll")) { return }

    $answer = Read-Host 'PostgreSQL needs Microsoft Visual C++ Redistributable. Install it now? [y/N]'
    if ($answer -ne 'y') { throw 'Install Microsoft Visual C++ Redistributable (x64) and run the script again.' }

    $installer = Join-Path (Get-Location) '.local/vc_redist.x64.exe'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vc14/vc_redist.x64.exe' -OutFile $installer
    $signature = Get-AuthenticodeSignature -LiteralPath $installer
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(^|,\s*)O=Microsoft Corporation(,|$)') {
        throw 'The downloaded Visual C++ installer has no valid Microsoft signature.'
    }
    $process = Start-Process -FilePath $installer -ArgumentList '/install','/quiet','/norestart' -Verb RunAs -Wait -PassThru
    if ($process.ExitCode -eq 3010) { throw 'Restart Windows to complete Visual C++ installation, then run the script again.' }
    if ($process.ExitCode -ne 0) { throw "Visual C++ installer exited with code $($process.ExitCode)." }
}

function Start-ProjectDatabase {
    param($Settings)
    Install-VisualCppRuntime
    Install-Archive 'postgresql-17.12' `
        'https://get.enterprisedb.com/postgresql/postgresql-17.12-4-windows-x64-binaries.zip' `
        'A8CC32B7B87F849FE02F53A07A08F5F3FEA1941BD607D347F1454E0502806A08' '.local/pgsql-dist'

    $bin = '.local/pgsql-dist/pgsql/bin'
    $data = '.local/pgdata'
    $pgctl = Join-Path $bin 'pg_ctl.exe'
    if (!(Test-Path -LiteralPath "$data/PG_VERSION")) {
        $passwordFile = '.local/init-password'
        try {
            Set-Content -LiteralPath $passwordFile -Value $Settings.DbPassword -Encoding ASCII
            Invoke-Checked (Join-Path $bin 'initdb.exe') @('-D', $data, '-U', 'fish_app', '--locale=C', '--encoding=UTF8', '--auth=scram-sha-256', "--pwfile=$passwordFile")
        } finally {
            Remove-Item -LiteralPath $passwordFile -ErrorAction SilentlyContinue
        }
    }
    & $pgctl status -D $data | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked $pgctl @('-D', $data, '-l', '.local/postgres.log', '-o', "-h 127.0.0.1 -p $($Settings.DbPort)", '-w', 'start')
    }

    $oldPassword = $env:PGPASSWORD
    try {
        $env:PGPASSWORD = $Settings.DbPassword
        $connection = @('-h', '127.0.0.1', '-p', "$($Settings.DbPort)", '-U', 'fish_app', '-w')
        $existing = Invoke-Checked (Join-Path $bin 'psql.exe') ($connection + @('-XAt', '-d', 'postgres', '-c', "SELECT 1 FROM pg_database WHERE datname = 'fishing'"))
        if ($existing -ne '1') {
            Invoke-Checked (Join-Path $bin 'createdb.exe') ($connection + @('fishing'))
        }
    } finally {
        $env:PGPASSWORD = $oldPassword
    }
}

Push-Location -LiteralPath $PSScriptRoot
try {
    if (!$IsWindows -and $env:OS -ne 'Windows_NT') { throw 'Run this script on Windows.' }
    New-Item -ItemType Directory -Path '.local' -Force | Out-Null
    $python = '.venv/Scripts/python.exe'
    if (!(Test-Path -LiteralPath $python)) {
        Install-Archive 'python-3.13.14' `
            'https://api.nuget.org/v3-flatcontainer/python/3.13.14/python.3.13.14.nupkg' `
            '9AC15CFA6CAB1115C83D48F2AF55C554EFA4D1BB044BBC4AB1C9D17AD426E16C' '.local/python-dist'
        Invoke-Checked '.local/python-dist/tools/python.exe' @('-m', 'venv', '.venv')
    }
    $requirementsHash = (Get-FileHash -LiteralPath 'requirements.txt').Hash
    $installedHash = if (Test-Path -LiteralPath '.venv/requirements.sha256') { Get-Content -LiteralPath '.venv/requirements.sha256' }
    if ($installedHash -ne $requirementsHash) {
        Invoke-Checked $python @('-m', 'pip', '--disable-pip-version-check', 'install', '-r', 'requirements.txt')
        Set-Content -LiteralPath '.venv/requirements.sha256' -Value $requirementsHash -Encoding ASCII
    }

    $settingsFile = '.local/settings.json'
    if (!(Test-Path -LiteralPath $settingsFile) -and !(Test-Path -LiteralPath '.env')) {
        @{
            DbPort = Get-FreePort 55442
            WebPort = Get-FreePort 5000
            DbPassword = New-Secret
            AdminPassword = (New-Secret).Substring(0, 20)
            SecretKey = New-Secret
        } | ConvertTo-Json | Set-Content -LiteralPath $settingsFile -Encoding ASCII
    }
    $managed = Test-Path -LiteralPath $settingsFile
    if ($managed) {
        $settings = Get-Content -LiteralPath $settingsFile -Raw | ConvertFrom-Json
        Start-ProjectDatabase $settings
        if (!(Test-Path -LiteralPath '.env')) {
            @(
                "DATABASE_URL=postgresql://fish_app:$($settings.DbPassword)@127.0.0.1:$($settings.DbPort)/fishing"
                "SECRET_KEY=$($settings.SecretKey)"
                'ADMIN_LOGIN=admin'
                "ADMIN_PASSWORD=$($settings.AdminPassword)"
                "APP_PORT=$($settings.WebPort)"
                'LOG_LEVEL=INFO'
                'SESSION_COOKIE_SECURE=0'
            ) | Set-Content -LiteralPath '.env' -Encoding ASCII
        }
    }
    Invoke-Checked $python @('-m', 'flask', '--app', 'fishing', 'init-db')
    if ($managed -and !(Test-Path -LiteralPath '.local/seeded')) {
        Invoke-Checked $python @('-m', 'flask', '--app', 'fishing', 'seed-db', '--if-empty')
        New-Item -ItemType File -Path '.local/seeded' -Force | Out-Null
    }

    $showLogin = @'
import os
from dotenv import load_dotenv

load_dotenv(".env")
print("\nOpen http://127.0.0.1:" + os.getenv("APP_PORT", "5000"))
print("Login: " + os.getenv("ADMIN_LOGIN", "admin"))
print("Password: " + os.environ["ADMIN_PASSWORD"])
print("Press Ctrl+C to stop the web server.\n")
'@
    $showLogin | & $python -
    if ($LASTEXITCODE -ne 0) { throw 'Could not read the local login settings.' }
    Invoke-Checked $python @('-m', 'fishing')
} finally {
    Pop-Location
}
