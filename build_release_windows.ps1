[CmdletBinding()]
param(
    [string] $OutputDirectory,
    [string] $PythonPackage,
    [string] $Wheelhouse,
    [string] $SourceCache,
    [string] $NativeCache,
    [switch] $BuildOnly
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
if (-not [OperatingSystem]::IsWindows() -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'This build requires PowerShell 7 and Windows x64.'
}
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $ProjectRoot ('release/windows-x64-' + [Guid]::NewGuid().ToString('N'))
}
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
if (Test-Path -LiteralPath $OutputDirectory) { throw 'Select a new output directory.' }
if ($PythonPackage) { $PythonPackage = (Resolve-Path -LiteralPath $PythonPackage).Path }
if ($Wheelhouse) { $Wheelhouse = (Resolve-Path -LiteralPath $Wheelhouse).Path }
if ($SourceCache) { $SourceCache = (Resolve-Path -LiteralPath $SourceCache).Path }
if ($NativeCache) { $NativeCache = (Resolve-Path -LiteralPath $NativeCache).Path }

function Invoke-Checked {
    param([string] $Program, [string[]] $Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with code $LASTEXITCODE" }
}

New-Item -ItemType Directory -Path $OutputDirectory | Out-Null
$config = Join-Path $ProjectRoot 'packaging/windows'
$toolchain = Get-Content -Raw -LiteralPath (Join-Path $config 'toolchain.json') | ConvertFrom-Json
$archive = Join-Path $OutputDirectory 'cpython.nupkg'
if ($PythonPackage) {
    Copy-Item -LiteralPath $PythonPackage -Destination $archive
} else {
    Invoke-WebRequest -Uri $toolchain.url -OutFile $archive -TimeoutSec 120
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -cne $toolchain.sha256) {
    throw 'CPython package hash mismatch.'
}
$base = Join-Path $OutputDirectory 'cpython'
[IO.Compression.ZipFile]::ExtractToDirectory($archive, $base)
$bootstrap = Join-Path $base 'tools/python.exe'
$nativeBuild = Join-Path $OutputDirectory 'native'
$nativeArguments = @('-I', (Join-Path $ProjectRoot 'scripts/windows_native_runtime.py'),
    (Join-Path $config 'toolchain.json'), $nativeBuild)
if ($NativeCache) { $nativeArguments += @('--cache', $NativeCache) }
Invoke-Checked $bootstrap $nativeArguments
# The staging interpreter must exit before replacing the OpenSSL DLLs it loaded.
foreach ($file in 'libcrypto-3.dll', 'libssl-3.dll', 'pyexpat.pyd', '_elementtree.pyd', '_zstd.pyd', 'Expat-LICENSE.txt', 'Zstandard-LICENSE.txt') {
    Copy-Item -LiteralPath (Join-Path $nativeBuild "runtime/$file") -Destination (Join-Path $base "tools/DLLs/$file")
}
$nativeActual = & $bootstrap -I -c 'import ssl, pyexpat, _elementtree; from compression import zstd; from xml.etree.ElementTree import fromstring; assert fromstring("<root/>").tag == "root"; assert zstd.decompress(zstd.compress(b"sample")) == b"sample"; print(ssl.OPENSSL_VERSION.split()[1], pyexpat.EXPAT_VERSION, zstd.zstd_version)'
$nativeExpected = "$($toolchain.native_updates.openssl.version) expat_$($toolchain.native_updates.expat.version) $($toolchain.native_updates.zstd.version)"
if ($LASTEXITCODE -ne 0 -or $nativeActual -cne $nativeExpected) { throw 'Native runtime version or smoke mismatch.' }
Write-Output "Verified runtime $nativeActual"
$venv = Join-Path $OutputDirectory 'env'
Invoke-Checked $bootstrap @('-I', '-m', 'venv', $venv)
$python = Join-Path $venv 'Scripts/python.exe'
$runtime = & $python -I -c 'import platform; print(platform.python_version(), platform.machine())'
if ($LASTEXITCODE -ne 0 -or $runtime -cne ($toolchain.python + ' AMD64')) { throw 'Runtime version or architecture mismatch.' }

$pipOptions = @('--index-url', 'https://pypi.org/simple', '--retries', '1', '--timeout', '30')
if ($Wheelhouse) { $pipOptions = @('--no-index', '--find-links', $Wheelhouse) }
Invoke-Checked $python (@('-I', '-m', 'pip', '--isolated', 'install', '--no-cache-dir', '--disable-pip-version-check',
    '--require-hashes', '--only-binary=:all:', '-r', (Join-Path $config 'requirements.lock')) + $pipOptions)
Invoke-Checked $python @('-I', '-m', 'pip', 'check')

Push-Location -LiteralPath $ProjectRoot
$buildEnvironment = @{ PYTHONPATH = $null; PYTHONNOUSERSITE = '1'; PYTHONIOENCODING = 'utf-8'; QT_QPA_PLATFORM = 'offscreen';
    LOCALAPPDATA = (Join-Path $OutputDirectory 'local-data'); APPDATA = (Join-Path $OutputDirectory 'roaming-data');
    TEMP = (Join-Path $OutputDirectory 'temp'); TMP = (Join-Path $OutputDirectory 'temp');
    PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'; PYTEST_ADDOPTS = $null; PYINSTALLER_CONFIG_DIR = (Join-Path $OutputDirectory 'pyinstaller-cache') }
$priorEnvironment = @{}
try {
    foreach ($directory in @('local-data', 'roaming-data', 'temp', 'pyinstaller-cache')) {
        New-Item -ItemType Directory -Path (Join-Path $OutputDirectory $directory) | Out-Null
    }
    foreach ($name in $buildEnvironment.Keys) {
        $priorEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $buildEnvironment[$name], 'Process')
    }
    if (-not $BuildOnly) {
        Invoke-Checked $python @('-m', 'pytest', '-o', 'addopts=', '-o', 'faulthandler_timeout=45', '-p', 'no:cacheprovider',
            '--basetemp', (Join-Path $OutputDirectory 'tests'), '--junitxml', (Join-Path $OutputDirectory 'tests.xml'), '-ra', '--tb=short')
    }
    $dist = Join-Path $OutputDirectory 'dist'
    Invoke-Checked $python @('-I', '-m', 'PyInstaller', '--noconfirm', '--distpath', $dist,
        '--workpath', (Join-Path $OutputDirectory 'build'), 'YouTubeDownloader.spec')
    $artifacts = Join-Path $OutputDirectory 'artifacts'
    $assemble = @('-I', 'scripts/windows_distribution.py', $artifacts, '--stage', (Join-Path $dist 'YouTubeDownloader'))
    if ($SourceCache) { $assemble += @('--sources', $SourceCache) }
    Invoke-Checked $python $assemble
    Write-Output "Local Windows candidate and checksums: $artifacts"
} finally {
    foreach ($name in $priorEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $priorEnvironment[$name], 'Process')
    }
    Pop-Location
}
