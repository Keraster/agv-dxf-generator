$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Cannot create Python environment' }
& '.venv/Scripts/python.exe' -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Cannot install dependencies' }
& '.venv/Scripts/python.exe' -m PyInstaller --noconfirm AGV_DXF_Generator.spec
if ($LASTEXITCODE -ne 0) { throw 'Cannot build executable' }
Write-Output 'Ready: dist/AGV_DXF_Generator.exe'
