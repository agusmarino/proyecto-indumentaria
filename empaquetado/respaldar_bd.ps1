<#
.SYNOPSIS
    Ejecuta un respaldo (pg_dump) de la base de datos local de SistemaIndumentaria.
.DESCRIPTION
    Invoca SistemaIndumentaria.exe --env <ruta> --respaldar-bd para generar una copia
    en formato custom (.dump) dentro de C:\ProgramData\SistemaIndumentaria\backups\
    con rotacion automatica de los ultimos 14 respaldos.
#>
[CmdletBinding()]
param(
    [string]$DirectorioApp = "C:\Program Files\SistemaIndumentaria",
    [string]$DirectorioDatos = "C:\ProgramData\SistemaIndumentaria",
    [string]$DirectorioDestino = ""
)

$ErrorActionPreference = "Stop"

$RutaExe = Join-Path $DirectorioApp "SistemaIndumentaria.exe"
$RutaEnv = Join-Path $DirectorioDatos ".env"

if (-not (Test-Path $RutaExe)) {
    throw "No se encontro '$RutaExe'."
}
if (-not (Test-Path $RutaEnv)) {
    throw "No se encontro el archivo de configuracion '$RutaEnv'."
}

$Argumentos = @("--env", $RutaEnv, "--respaldar-bd")
if ($DirectorioDestino) {
    $Argumentos += @("--dir-respaldo", $DirectorioDestino)
}

Write-Host "==> Generando respaldo de PostgreSQL local..." -ForegroundColor Cyan
& $RutaExe @Argumentos
if ($LASTEXITCODE -ne 0) {
    throw "El respaldo de la base de datos fallo con codigo de salida $LASTEXITCODE. Revise los logs en '$DirectorioDatos\logs'."
}

Write-Host "==> Respaldo completado con exito en '$DirectorioDatos\backups'." -ForegroundColor Green
