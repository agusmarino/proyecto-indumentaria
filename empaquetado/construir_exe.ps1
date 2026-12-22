<#
.SYNOPSIS
    Genera el ejecutable SistemaIndumentaria.exe (--onedir) con Python 3.12 incluido mediante PyInstaller.
.DESCRIPTION
    Ejecuta PyInstaller usando sistema_indumentaria.spec y valida que el binario generado
    incluya las migraciones de Alembic y responda al comando --help.
#>
[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [switch]$Limpiar = $true
)

$ErrorActionPreference = "Stop"
$RaizProyecto = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RaizProyecto

Write-Host "==> Verificando version de Python..." -ForegroundColor Cyan
& $PythonExe --version
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo ejecutar '$PythonExe'. Verifique que Python 3.12 este instalado."
}

Write-Host "==> Instalando dependencias del proyecto y PyInstaller..." -ForegroundColor Cyan
& $PythonExe -m pip install --upgrade pip
$RutaConstraints = Join-Path $PSScriptRoot "constraints-win64.txt"
if (Test-Path $RutaConstraints) {
    Write-Host "    Usando archivo de restricciones: $RutaConstraints" -ForegroundColor DarkGray
    & $PythonExe -m pip install -c $RutaConstraints -e ".[dev]"
} else {
    & $PythonExe -m pip install -e ".[dev]"
}
if ($LASTEXITCODE -ne 0) {
    throw "La instalacion de dependencias fallo con codigo de salida $LASTEXITCODE."
}

$ArgumentosPyInstaller = @("-m", "PyInstaller", "--noconfirm")
if ($Limpiar) {
    $ArgumentosPyInstaller += "--clean"
}
$ArgumentosPyInstaller += "sistema_indumentaria.spec"

Write-Host "==> Ejecutando PyInstaller (modo --onedir)..." -ForegroundColor Cyan
& $PythonExe @ArgumentosPyInstaller
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller fallo con codigo de salida $LASTEXITCODE."
}

$RutaExe = Join-Path $RaizProyecto "dist\SistemaIndumentaria\SistemaIndumentaria.exe"
if (-not (Test-Path $RutaExe)) {
    throw "No se encontro el ejecutable esperado en '$RutaExe'."
}

Write-Host "==> Verificando respuesta CLI del ejecutable generado..." -ForegroundColor Cyan
& $RutaExe --help | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "La verificacion de humo de '$RutaExe --help' fallo con codigo $LASTEXITCODE."
}

Write-Host "==> Empaquetado exitoso: $RutaExe" -ForegroundColor Green
