<#
.SYNOPSIS
    Verifica la instalacion y ejecucion del sistema en una PC con Windows 10 limpia.
.DESCRIPTION
    Comprueba:
    1. Existencia de SistemaIndumentaria.exe en Program Files.
    2. Existencia de %ProgramData%\SistemaIndumentaria\.env, logs\ y certificados\.
    3. Servicio local de PostgreSQL en ejecucion (Running).
    4. Ejecucion exitosa de SistemaIndumentaria.exe --verificar-entorno (conexion y migraciones Alembic).
#>
[CmdletBinding()]
param(
    [string]$DirectorioApp = "C:\Program Files\SistemaIndumentaria",
    [string]$DirectorioDatos = "C:\ProgramData\SistemaIndumentaria"
)

$ErrorActionPreference = "Stop"

Write-Host "==> 1. Verificando binarios instalados en '$DirectorioApp'..." -ForegroundColor Cyan
$RutaExe = Join-Path $DirectorioApp "SistemaIndumentaria.exe"
if (-not (Test-Path $RutaExe)) {
    throw "No se encontro '$RutaExe'."
}

Write-Host "==> 2. Verificando estructura en '$DirectorioDatos'..." -ForegroundColor Cyan
$RutaEnv = Join-Path $DirectorioDatos ".env"
$RutaLogs = Join-Path $DirectorioDatos "logs"
$RutaCertificados = Join-Path $DirectorioDatos "certificados"

foreach ($Ruta in @($RutaEnv, $RutaLogs, $RutaCertificados)) {
    if (-not (Test-Path $Ruta)) {
        throw "Falta el archivo o carpeta requerida: '$Ruta'."
    }
}

Write-Host "==> 3. Verificando servicio de PostgreSQL local..." -ForegroundColor Cyan
$ServiciosPG = Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue
if ($null -eq $ServiciosPG -or $ServiciosPG.Count -eq 0) {
    throw "No se encontro ningun servicio de PostgreSQL instalado en Windows."
}
$ServicioActivo = $ServiciosPG | Where-Object { $_.Status -eq "Running" }
if ($null -eq $ServicioActivo) {
    throw "El servicio de PostgreSQL esta instalado pero no se encuentra en estado 'Running'."
}
Write-Host "    Servicio activo: $($ServicioActivo[0].Name) ($($ServicioActivo[0].Status))" -ForegroundColor Green

Write-Host "==> 4. Ejecutando verificacion integral del entorno y migraciones..." -ForegroundColor Cyan
& $RutaExe --env $RutaEnv --verificar-entorno
if ($LASTEXITCODE -ne 0) {
    throw "La verificacion del entorno (conexion a PostgreSQL y migraciones Alembic) fallo con codigo $LASTEXITCODE."
}

Write-Host "==> Verificacion en Windows 10 completada con exito." -ForegroundColor Green
