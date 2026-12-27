# Construit l'application Windows puis l'installeur.
#
#   pwsh -File packaging\build.ps1
#
# Étapes : PyInstaller (mode « onefolder ») -> nettoyage des données de test ->
# Inno Setup (installeur par utilisateur, sans droits administrateur).
#
# Sorties :
#   dist\BordereauxVentes\BordereauxVentes.exe        (programme)
#   packaging\Output\BordereauxVentes-Setup-3.7.exe   (installeur)
param(
    [string]$Python = "python",
    [string]$Iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    # environnement de développement local prioritaire s'il existe (.venv ignoré par git)
    if ($Python -eq "python" -and (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
        $Python = ".venv\Scripts\python.exe"
    }
    Write-Host "== PyInstaller" -ForegroundColor Cyan
    & $Python -m PyInstaller "packaging\BordereauxVentes.spec" --noconfirm
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller a échoué ($LASTEXITCODE)" }

    # Les données ne doivent jamais partir avec le programme.
    foreach ($stale in @("dist\BordereauxVentes\data", "dist\BordereauxVentes\dist")) {
        if (Test-Path -LiteralPath $stale) { Remove-Item -LiteralPath $stale -Recurse -Force }
    }

    if (-not (Test-Path -LiteralPath $Iscc)) {
        throw "Inno Setup introuvable : $Iscc (installe-le ou passe -Iscc <chemin>)"
    }
    Write-Host "== Inno Setup" -ForegroundColor Cyan
    & $Iscc "packaging\installer.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup a échoué ($LASTEXITCODE)" }

    Write-Host "== Terminé" -ForegroundColor Green
    Get-ChildItem "packaging\Output\*.exe" | Select-Object Name, @{n = "Mo"; e = { [math]::Round($_.Length / 1MB, 1) } }
}
finally {
    Pop-Location
}
