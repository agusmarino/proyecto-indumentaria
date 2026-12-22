<#
.SYNOPSIS
    Instala y configura automaticamente el driver WinUSB para la impresora termica SPRT (VID 0483 / PID 5720) en Windows 10/11.
.DESCRIPTION
    1. Verifica privilegios de Administrador (requeridos para instalar drivers en Windows).
    2. Detecta si la impresora termica USB esta conectada a la PC.
    3. Instala de forma desatendida el driver WinUSB utilizando wdi-simple.exe (libwdi), o en su defecto prepara Zadig con zadig.ini preconfigurado.
    4. Asegura la configuracion en C:\ProgramData\SistemaIndumentaria\.env.
#>
[CmdletBinding()]
param(
    [string]$VendorId = "0x0483",
    [string]$ProductId = "0x5720",
    [string]$NombreDispositivo = "SPRT Printer",
    [string]$DirectorioDatos = "C:\ProgramData\SistemaIndumentaria",
    [switch]$Silencioso = $false,
    [switch]$ForzarEnv = $false
)

$ErrorActionPreference = "Stop"

# 1. Asegurar privilegios de Administrador
$EsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $EsAdmin) {
    if (-not $Silencioso) {
        Write-Host "Elevando permisos a Administrador para la instalacion del driver..." -ForegroundColor Yellow
    }
    $ArgumentosElevados = "-ExecutionPolicy Bypass -File `"$PSCommandPath`" -VendorId `"$VendorId`" -ProductId `"$ProductId`" -NombreDispositivo `"$NombreDispositivo`" -DirectorioDatos `"$DirectorioDatos`""
    if ($Silencioso) {
        $ArgumentosElevados += " -Silencioso"
    }
    if ($ForzarEnv) {
        $ArgumentosElevados += " -ForzarEnv"
    }
    Start-Process -FilePath "powershell.exe" -ArgumentList $ArgumentosElevados -Verb RunAs
    exit 0
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "   Configuracion de Impresora Termica USB (Windows 10/11)  " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "Dispositivo: $NombreDispositivo (VID: $VendorId, PID: $ProductId)"

# 2. Detectar si el dispositivo USB esta conectado
$VidLimpio = $VendorId.Replace("0x", "").ToUpper()
$PidLimpio = $ProductId.Replace("0x", "").ToUpper()

$DispositivoEncontrado = Get-CimInstance Win32_PnPEntity -Filter "DeviceID LIKE '%$VidLimpio%' AND DeviceID LIKE '%$PidLimpio%'" -ErrorAction SilentlyContinue

if ($DispositivoEncontrado) {
    Write-Host "[OK] Impresora USB detectada en el sistema: $($DispositivoEncontrado.Name)" -ForegroundColor Green
} else {
    Write-Host "[AVISO] La impresora no parece estar conectada o encendida en este momento." -ForegroundColor Yellow
    Write-Host "        Se registrara la configuracion y el driver se asociara al conectarla." -ForegroundColor Yellow
}

# 3. Buscar la herramienta de instalacion automatica wdi-simple.exe
$CandidatosWdi = @(
    (Join-Path $PSScriptRoot "wdi-simple.exe"),
    (Join-Path $PSScriptRoot "redist\wdi-simple.exe"),
    (Join-Path $PSScriptRoot "..\redist\wdi-simple.exe"),
    "C:\Program Files\SistemaIndumentaria\redist\wdi-simple.exe"
)

$RutaWdi = $null
foreach ($Candidato in $CandidatosWdi) {
    if (Test-Path $Candidato) {
        $RutaWdi = (Resolve-Path $Candidato).Path
        break
    }
}

if ($RutaWdi) {
    Write-Host "==> Instalando driver WinUSB desatendido con wdi-simple..." -ForegroundColor Cyan
    # -t 0: WinUSB, -b: modo batch desatendido, -v: VID, -p: PID, -n: Nombre
    $Proceso = Start-Process -FilePath $RutaWdi -ArgumentList "-n `"$NombreDispositivo`" -m `"Spirit`" -v $VendorId -p $ProductId -t 0 -b --timeout 60000" -Wait -PassThru -NoNewWindow
    if ($Proceso.ExitCode -eq 0) {
        Write-Host "[OK] Driver WinUSB instalado y asociado correctamente." -ForegroundColor Green
    } else {
        Write-Warning "wdi-simple finalizo con codigo de salida $($Proceso.ExitCode)."
    }
} else {
    # Si no esta wdi-simple, verificar si existe zadig.exe para generar zadig.ini preconfigurado
    $CandidatosZadig = @(
        (Join-Path $PSScriptRoot "zadig.exe"),
        (Join-Path $PSScriptRoot "redist\zadig.exe"),
        (Join-Path $PSScriptRoot "..\redist\zadig.exe"),
        "C:\Program Files\SistemaIndumentaria\redist\zadig.exe"
    )
    $RutaZadig = $null
    foreach ($Candidato in $CandidatosZadig) {
        if (Test-Path $Candidato) {
            $RutaZadig = (Resolve-Path $Candidato).Path
            break
        }
    }

    if ($RutaZadig) {
        Write-Host "==> Generando archivo zadig.ini con parametros preconfigurados..." -ForegroundColor Cyan
        $DirZadig = Split-Path $RutaZadig -Parent
        $RutaIni = Join-Path $DirZadig "zadig.ini"
        $ContenidoIni = @"
[options]
log_level = 2
list_all_devices = 1
advanced_mode = 0
extract_files = 0
certificate_install = 1

[device]
description = "$NombreDispositivo"
vid = $VendorId
pid = $ProductId
driver = "WinUSB"
"@
        Set-Content -Path $RutaIni -Value $ContenidoIni -Encoding ASCII
        if ($Silencioso) {
            Write-Host "[AVISO] zadig.ini preconfigurado en '$RutaIni'." -ForegroundColor Yellow
            Write-Host "        En modo silencioso no se abre la interfaz de Zadig; ejecute el acceso directo 'Configurar Impresora Termica USB' para finalizar el driver." -ForegroundColor Yellow
        } else {
            Write-Host "==> Abriendo Zadig con preconfiguracion lista..." -ForegroundColor Cyan
            Write-Host "    (Seleccione la impresora y haga clic en 'Replace Driver' o 'Install Driver')" -ForegroundColor Yellow
            Start-Process -FilePath $RutaZadig -Wait
        }
    } else {
        Write-Host "[INFO] Para la instalacion del driver WinUSB:" -ForegroundColor Yellow
        Write-Host "       1. Descargue Zadig desde https://zadig.akeo.ie/"
        Write-Host "       2. En Options marque 'List All Devices'"
        Write-Host "       3. Seleccione '$NombreDispositivo' (VID $VendorId, PID $ProductId) y pulse 'Replace Driver' con WinUSB."
    }
}

# 4. Asegurar configuracion en .env de la aplicacion (sin sobrescribir red ni otro modelo USB salvo -ForzarEnv)
$RutaEnv = Join-Path $DirectorioDatos ".env"
if (Test-Path $RutaEnv) {
    $Lineas = Get-Content -Path $RutaEnv -Encoding UTF8
    $ModoActual = ""
    $VendorActual = ""
    $ProductActual = ""
    foreach ($Linea in $Lineas) {
        if ($Linea -match "^IMPRESORA_MODO=(.*)$") { $ModoActual = $Matches[1].Trim().ToLower() }
        if ($Linea -match "^IMPRESORA_USB_ID_VENDOR=(.*)$") { $VendorActual = $Matches[1].Trim().ToLower() }
        if ($Linea -match "^IMPRESORA_USB_ID_PRODUCT=(.*)$") { $ProductActual = $Matches[1].Trim().ToLower() }
    }

    $TieneConfigPersonalizada = (
        $ModoActual -eq "red" -or
        ($ModoActual -eq "usb" -and $VendorActual -ne "" -and $VendorActual -ne $VendorId.ToLower()) -or
        ($ModoActual -eq "usb" -and $ProductActual -ne "" -and $ProductActual -ne $ProductId.ToLower())
    )

    if ($TieneConfigPersonalizada -and -not $ForzarEnv) {
        Write-Host "[INFO] Se detecto una configuracion de impresora personalizada en '$RutaEnv' (modo='$ModoActual', vendor='$VendorActual', product='$ProductActual')." -ForegroundColor Yellow
        Write-Host "       Se conserva sin cambios. Use -ForzarEnv si desea sobrescribirla con los valores SPRT." -ForegroundColor Yellow
    } else {
        Write-Host "==> Actualizando configuracion de impresora en '$RutaEnv'..." -ForegroundColor Cyan
        $NuevasLineas = @()
        $ValoresImpresora = [ordered]@{
            "IMPRESORA_MODO"           = "usb"
            "IMPRESORA_USB_ID_VENDOR"  = $VendorId
            "IMPRESORA_USB_ID_PRODUCT" = $ProductId
            "IMPRESORA_USB_IN_EP"      = "0x81"
            "IMPRESORA_USB_OUT_EP"     = "0x01"
            "IMPRESORA_ANCHO_COLUMNAS" = "48"
        }
        $ClavesEncontradas = @{}

        foreach ($Linea in $Lineas) {
            $Reemplazada = $false
            foreach ($Clave in $ValoresImpresora.Keys) {
                if ($Linea -match "^${Clave}=") {
                    $NuevasLineas += "${Clave}=$($ValoresImpresora[$Clave])"
                    $ClavesEncontradas[$Clave] = $true
                    $Reemplazada = $true
                    break
                }
            }
            if (-not $Reemplazada) {
                $NuevasLineas += $Linea
            }
        }

        $Faltantes = @($ValoresImpresora.Keys | Where-Object { -not $ClavesEncontradas.ContainsKey($_) })
        if ($Faltantes.Count -gt 0) {
            if (-not $ClavesEncontradas.ContainsKey("IMPRESORA_USB_ID_VENDOR")) {
                $NuevasLineas += ""
                $NuevasLineas += "# Impresora termica USB"
            }
            foreach ($Clave in $Faltantes) {
                $NuevasLineas += "${Clave}=$($ValoresImpresora[$Clave])"
            }
        }

        # Escribir siempre UTF-8 sin BOM (compatible con PowerShell 5.1 en Windows 10 y python-dotenv)
        $Utf8SinBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllLines($RutaEnv, [string[]]$NuevasLineas, $Utf8SinBom)
        Write-Host "[OK] Archivo .env configurado con exito (UTF-8 sin BOM)." -ForegroundColor Green
    }
}

Write-Host "==========================================================" -ForegroundColor Green
Write-Host "Configuracion de impresora termica finalizada." -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green
