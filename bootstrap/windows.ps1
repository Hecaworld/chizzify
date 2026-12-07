$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
function Valid-Python($exe, $prefix) {
    try {
        & $exe @prefix -c "import sys,struct;sys.exit(0 if sys.version_info >= (3,10) and struct.calcsize('P')==8 else 1)" 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
}
try {
    $runtime = Join-Path $root 'runtime\python\python.exe'
    $exe = $null; $prefix = @()
    if ((Test-Path -LiteralPath $runtime) -and (Valid-Python $runtime @())) { $exe = $runtime }
    if (-not $exe -and (Get-Command py -ErrorAction SilentlyContinue)) {
        if (Valid-Python 'py' @('-3')) { $exe = 'py'; $prefix = @('-3') }
    }
    if (-not $exe) {
        foreach ($reg in @('HKCU:\Software\Python\PythonCore','HKLM:\Software\Python\PythonCore')) {
            if (Test-Path $reg) {
                foreach ($version in (Get-ChildItem $reg | Sort-Object PSChildName -Descending)) {
                    $key = Join-Path $version.PSPath 'InstallPath'
                    if (Test-Path $key) {
                        $candidate = Join-Path (Get-Item $key).GetValue('') 'python.exe'
                        if ((Test-Path -LiteralPath $candidate) -and (Valid-Python $candidate @())) { $exe = $candidate; break }
                    }
                }
            }
            if ($exe) { break }
        }
    }
    if (-not $exe) {
        Add-Type -AssemblyName System.Windows.Forms
        $answer = [System.Windows.Forms.MessageBox]::Show('Chizzify needs Python. Download the verified Python 3.14.10 installer from python.org and install it inside this Chizzify folder? This does not change other Python installations.', 'Chizzify first-time setup', 'YesNo', 'Question')
        if ($answer -ne 'Yes') { throw 'Python installation cancelled. No setup was completed.' }
        $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
        if ($arch -eq 'ARM64') {
            $file = 'python-3.14.10-arm64.exe'
            $hash = '5b9547e4edae2f6fb2fbfec5e26cf91b4ea191e3b07f7727d5a2c5c2cca93ed3'
        } elseif ($arch -eq 'AMD64') {
            $file = 'python-3.14.10-amd64.exe'
            $hash = '92480239264744fe0386a1bd8275786fefa126e3129e56a68e22b52c73329965'
        } else { throw 'This installer supports 64-bit Windows (Intel/AMD or ARM64).' }
        $cache = Join-Path $root 'runtime\downloads'
        New-Item -ItemType Directory -Force -Path $cache | Out-Null
        $download = Join-Path $cache $file
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Write-Host 'Downloading Python from python.org. Please wait...'
        Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/3.14.10/$file" -OutFile $download
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $download).Hash.ToLowerInvariant() -ne $hash) { throw 'Python download checksum mismatch. Nothing was executed.' }
        $signature = Get-AuthenticodeSignature -LiteralPath $download
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'Python installer publisher verification failed. Nothing was executed.' }
        Write-Host 'Installing Python in this folder. Please wait...'
        $target = Join-Path $root 'runtime\python'
        $args = "/quiet InstallAllUsers=0 TargetDir=`"$target`" Include_launcher=0 InstallLauncherAllUsers=0 Include_test=0 PrependPath=0 AssociateFiles=0 Shortcuts=0"
        $proc = Start-Process -FilePath $download -ArgumentList $args -Wait -PassThru
        if ($proc.ExitCode -notin @(0,3010)) { throw "Python installation failed with code $($proc.ExitCode)." }
        if (-not (Valid-Python $runtime @())) { throw 'Python is not ready. If Windows requested a restart, restart and reopen Start Chizzify.' }
        $exe = $runtime
    }
    & $exe @prefix (Join-Path $root 'start.py')
    if ($LASTEXITCODE -ne 0) { throw "Setup exited with code $LASTEXITCODE. Read the message above." }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
