<#
.SYNOPSIS
    Compila el instalador completo de Windows (InstaladorSistemaIndumentaria.exe) con Inno Setup 6.
.DESCRIPTION
    1. Construye dist\SistemaIndumentaria\SistemaIndumentaria.exe si no se omite -OmitirBuildExe.
    2. Verifica la presencia del instalador redistribuible de PostgreSQL 16 en empaquetado\redist\.
    3. Invoca ISCC.exe sobre empaquetado\instalador.iss para producir dist\InstaladorSistemaIndumentaria.exe.
#>
[CmdletBinding()]
param(
    [string]$RutaISCC = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    [switch]$OmitirBuildExe = $false
)

$ErrorActionPreference = "Stop"
$RaizProyecto = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

if (-not $OmitirBuildExe) {
    $ScriptExe = Join-Path $PSScriptRoot "construir_exe.ps1"
    & $ScriptExe
}

$RutaInstaladorPostgres = Join-Path $PSScriptRoot "redist\postgresql-16-windows-x64.exe"
if (-not (Test-Path $RutaInstaladorPostgres)) {
    throw "No se encontro el instalador de PostgreSQL en '$RutaInstaladorPostgres'. Descargue el instalador oficial de EnterpriseDB (PostgreSQL 16 Windows x86-64) y ubiquelo en esa ruta antes de compilar el instalador."
}

if (-not (Test-Path $RutaISCC)) {
    $ComandoISCC = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if ($null -ne $ComandoISCC) {
        $RutaISCC = $ComandoISCC.Source
    } else {
        throw "No se encontro Inno Setup (ISCC.exe) en '$RutaISCC' ni en el PATH."
    }
}

$RutaScriptIss = Join-Path $PSScriptRoot "instalador.iss"
Write-Host "==> Compilando instalador con Inno Setup: $RutaScriptIss" -ForegroundColor Cyan
& $RutaISCC $RutaScriptIss
if ($LASTEXITCODE -ne 0) {
    throw "La compilacion de Inno Setup fallo con codigo $LASTEXITCODE."
}

$RutaSetupFinal = Join-Path $RaizProyecto "dist\InstaladorSistemaIndumentaria.exe"
if (-not (Test-Path $RutaSetupFinal)) {
    throw "No se genero el instalador esperado en '$RutaSetupFinal'."
}

Write-Host "==> Instalador generado exitosamente en: $RutaSetupFinal" -ForegroundColor Green
