param([switch]$Product, [string]$IsccPath = '')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Cannot create Python environment' }
& '.venv/Scripts/python.exe' -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Cannot install dependencies' }
& '.venv/Scripts/python.exe' -m PyInstaller --noconfirm AGV_DXF_Generator.spec
if ($LASTEXITCODE -ne 0) { throw 'Cannot build executable' }
if ($Product) {
    & '.venv/Scripts/python.exe' release.py --exe dist/AGV_DXF_Generator.exe --output dist
    if ($LASTEXITCODE -ne 0) { throw 'Cannot package product' }
    if ($IsccPath) {
        $productVersion = & '.venv/Scripts/python.exe' -c 'from agv_core import VERSION; print(VERSION)'
        $releasePath = Join-Path $PSScriptRoot "dist/AGV-Metki-$productVersion"
        $installerPath = Join-Path $PSScriptRoot 'dist'
        & $IsccPath "/DAppVersion=$productVersion" "/DReleaseDir=$releasePath" "/DInstallerDir=$installerPath" installer.iss
        if ($LASTEXITCODE -ne 0) { throw 'Cannot build installer' }
    }
}
Write-Output 'Ready: dist/AGV_DXF_Generator.exe'
