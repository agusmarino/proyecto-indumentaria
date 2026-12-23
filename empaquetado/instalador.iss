; Script de Inno Setup 6 para el Sistema de Gestion de Tienda de Indumentaria
; Empaqueta SistemaIndumentaria.exe (--onedir), instala PostgreSQL 16 local de forma
; desatendida si no existe una instancia activa, genera %ProgramData%\SistemaIndumentaria\.env
; (escapando correctamente la clave en URL_BD_LOCAL y escribiendo UTF-8 sin BOM),
; crea la base de datos local aplicando todas las migraciones de Alembic verificando
; codigos de salida y configura respaldos diarios automaticos.

#define NombreApp "Sistema de Gestion - Tienda de Indumentaria"
#define NombreCortoApp "SistemaIndumentaria"
#define VersionApp "0.1.4"
#define EditorialApp "Tienda de Indumentaria"
#define EjecutableApp "SistemaIndumentaria.exe"
#define RutaDistExe "..\dist\SistemaIndumentaria"
#define InstaladorPostgres "redist\postgresql-16-windows-x64.exe"

[Setup]
AppId={{8F94A542-5E1B-4D7E-9A34-7C2F5D8C1013}
AppName={#NombreApp}
AppVersion={#VersionApp}
AppPublisher={#EditorialApp}
DefaultDirName={autopf}\{#NombreCortoApp}
DefaultGroupName={#NombreApp}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=InstaladorSistemaIndumentaria-v{#VersionApp}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#EjecutableApp}

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "driverimpresora"; Description: "Configurar driver USB (WinUSB) para impresora termica SPRT"; GroupDescription: "Dispositivos adicionales:"; Flags: checkedonce
Name: "respaldoautomatico"; Description: "Programar respaldo diario automatico de la base de datos local (21:00 hs)"; GroupDescription: "Mantenimiento y seguridad:"; Flags: checkedonce

[Dirs]
Name: "{commonappdata}\{#NombreCortoApp}"; Permissions: users-modify
Name: "{commonappdata}\{#NombreCortoApp}\logs"; Permissions: users-modify
Name: "{commonappdata}\{#NombreCortoApp}\certificados"; Permissions: users-modify
Name: "{commonappdata}\{#NombreCortoApp}\backups"; Permissions: users-modify
Name: "{app}\herramientas"; Permissions: users-modify
Name: "{app}\redist"; Permissions: users-modify

[Files]
; Binarios de la aplicacion generados por PyInstaller (--onedir)
Source: "{#RutaDistExe}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Herramientas de configuracion de dispositivos y respaldos
Source: "instalar_driver_impresora.ps1"; DestDir: "{app}\herramientas"; Flags: ignoreversion
Source: "respaldar_bd.ps1"; DestDir: "{app}\herramientas"; Flags: ignoreversion
#if FileExists("redist\wdi-simple.exe")
Source: "redist\wdi-simple.exe"; DestDir: "{app}\redist"; Flags: ignoreversion
#endif
#if FileExists("redist\zadig.exe")
Source: "redist\zadig.exe"; DestDir: "{app}\redist"; Flags: ignoreversion
#endif
; Instalador oficial de PostgreSQL 16 (EnterpriseDB) para aprovisionamiento offline
Source: "{#InstaladorPostgres}"; DestDir: "{tmp}"; Flags: ignoreversion deleteafterinstall; Check: DebeExtraerInstaladorPostgres

[Icons]
Name: "{autoprograms}\{#NombreApp}"; Filename: "{app}\{#EjecutableApp}"
Name: "{autoprograms}\Configuracion de {#NombreCortoApp}"; Filename: "{commonappdata}\{#NombreCortoApp}"
Name: "{autoprograms}\Respaldar Base de Datos"; Filename: "powershell.exe"; \
    Parameters: "-ExecutionPolicy Bypass -File ""{app}\herramientas\respaldar_bd.ps1"""; \
    IconFilename: "{app}\{#EjecutableApp}"
Name: "{autoprograms}\Configurar Impresora Termica USB"; Filename: "powershell.exe"; \
    Parameters: "-ExecutionPolicy Bypass -File ""{app}\herramientas\instalar_driver_impresora.ps1"""; \
    IconFilename: "{app}\{#EjecutableApp}"
Name: "{autodesktop}\{#NombreApp}"; Filename: "{app}\{#EjecutableApp}"; Tasks: desktopicon

[Run]
; 1. Configurar driver USB e impresora termica si la tarea fue seleccionada
Filename: "powershell.exe"; \
    Parameters: "-ExecutionPolicy Bypass -File ""{app}\herramientas\instalar_driver_impresora.ps1"" -Silencioso"; \
    StatusMsg: "Configurando driver USB para impresora termica SPRT..."; \
    Flags: waituntilterminated runhidden; \
    Tasks: driverimpresora

; 2. Programar respaldo diario automatico en el Programador de Tareas de Windows
Filename: "schtasks.exe"; \
    Parameters: "/Create /TN ""{#NombreCortoApp}_RespaldoDiario"" /TR ""\""{app}\{#EjecutableApp}\"" --env \""{commonappdata}\{#NombreCortoApp}\.env\"" --respaldar-bd"" /SC DAILY /ST 21:00 /RU SYSTEM /F"; \
    StatusMsg: "Programando respaldo diario automatico de la base de datos..."; \
    Flags: waituntilterminated runhidden; \
    Tasks: respaldoautomatico

; 3. Opcion para iniciar el sistema al finalizar el asistente
Filename: "{app}\{#EjecutableApp}"; \
    Description: "Iniciar {#NombreApp}"; \
    Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "schtasks.exe"; Parameters: "/Delete /TN ""{#NombreCortoApp}_RespaldoDiario"" /F"; Flags: runhidden; RunOnceId: "EliminarTareaRespaldo"

[Code]
var
  PaginaConfigBD: TInputQueryWizardPage;

procedure InitializeWizard();
begin
  PaginaConfigBD := CreateInputQueryPage(
    wpSelectTasks,
    'Configuracion de PostgreSQL Local',
    'Parametros para la instancia local de PostgreSQL (se instala siempre como base principal o de respaldo).',
    'Indique el puerto, nombre de la base de datos y clave del usuario postgres local. ' +
    'El modo de operacion (local o nube con Supabase) se elige en %ProgramData%\SistemaIndumentaria\.env.'
  );
  PaginaConfigBD.Add('Puerto de PostgreSQL local:', False);
  PaginaConfigBD.Add('Nombre de la base de datos local:', False);
  PaginaConfigBD.Add('Clave del superusuario (postgres):', True);

  PaginaConfigBD.Values[0] := '5432';
  PaginaConfigBD.Values[1] := 'indumentaria_local';
  PaginaConfigBD.Values[2] := 'indumentaria_pg_local';
end;

function EsNombreBDValido(const Nombre: String): Boolean;
var
  I: Integer;
  C: Char;
begin
  Result := False;
  if Length(Nombre) = 0 then
    Exit;
  C := Nombre[1];
  if not (((C >= 'A') and (C <= 'Z')) or ((C >= 'a') and (C <= 'z')) or (C = '_')) then
    Exit;
  for I := 2 to Length(Nombre) do
  begin
    C := Nombre[I];
    if not (((C >= 'A') and (C <= 'Z')) or ((C >= 'a') and (C <= 'z')) or ((C >= '0') and (C <= '9')) or (C = '_')) then
      Exit;
  end;
  Result := True;
end;

function CodificarComponenteURL(const Valor: String): String;
var
  I: Integer;
  C: Char;
begin
  Result := '';
  for I := 1 to Length(Valor) do
  begin
    C := Valor[I];
    if ((C >= 'A') and (C <= 'Z')) or
       ((C >= 'a') and (C <= 'z')) or
       ((C >= '0') and (C <= '9')) or
       (C = '-') or (C = '_') or (C = '.') or (C = '~') then
      Result := Result + C
    else
      Result := Result + '%' + Format('%.2X', [Ord(C)]);
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  PuertoNum: Integer;
  NombreBD: String;
  Clave: String;
begin
  Result := True;
  if CurPageID = PaginaConfigBD.ID then
  begin
    PuertoNum := StrToIntDef(Trim(PaginaConfigBD.Values[0]), -1);
    if (PuertoNum < 1) or (PuertoNum > 65535) then
    begin
      MsgBox('Debe indicar un puerto numerico valido para PostgreSQL local (entre 1 y 65535, ej. 5432).', mbError, MB_OK);
      Result := False;
      Exit;
    end;

    NombreBD := Trim(PaginaConfigBD.Values[1]);
    if not EsNombreBDValido(NombreBD) then
    begin
      MsgBox('El nombre de la base de datos local debe comenzar con letra o guion bajo y contener solo letras, digitos o guion bajo (ej. indumentaria_local).', mbError, MB_OK);
      Result := False;
      Exit;
    end;

    Clave := Trim(PaginaConfigBD.Values[2]);
    if Length(Clave) < 8 then
    begin
      MsgBox('La clave de PostgreSQL local debe tener al menos 8 caracteres.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Pos('"', Clave) > 0 then
    begin
      MsgBox('La clave de PostgreSQL local no puede contener comillas dobles (").', mbError, MB_OK);
      Result := False;
      Exit;
    end;
  end;
end;

function ObtenerPuertoPostgres(Param: String): String;
begin
  Result := Trim(PaginaConfigBD.Values[0]);
end;

function ObtenerNombreBDLocal(Param: String): String;
begin
  Result := Trim(PaginaConfigBD.Values[1]);
end;

function ObtenerClavePostgres(Param: String): String;
begin
  Result := Trim(PaginaConfigBD.Values[2]);
end;

function ExisteServicioPostgres(): Boolean;
var
  CodigoSalida: Integer;
begin
  Result := False;
  if RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\postgresql-x64-16') or
     RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\postgresql-x64-15') or
     RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\postgresql-x64-14') then
  begin
    Result := True;
    Exit;
  end;
  if Exec('sc.exe', 'query postgresql-x64-16', '', SW_HIDE, ewWaitUntilTerminated, CodigoSalida) then
  begin
    if CodigoSalida = 0 then
      Result := True;
  end;
end;

function DebeExtraerInstaladorPostgres(): Boolean;
begin
  Result := not ExisteServicioPostgres();
end;

function DebeInstalarPostgresLocal(): Boolean;
begin
  Result := not ExisteServicioPostgres();
end;

procedure GenerarArchivoEnvInicial();
var
  RutaEnv: String;
  DirDatos: String;
  UrlLocal: String;
  NL: String;
  TextoEnv: String;
begin
  DirDatos := ExpandConstant('{commonappdata}\{#NombreCortoApp}');
  RutaEnv := DirDatos + '\.env';

  if FileExists(RutaEnv) then
  begin
    Log('El archivo .env ya existe en ' + RutaEnv + '; se conserva la configuracion existente.');
    Exit;
  end;

  UrlLocal := 'postgresql+psycopg://postgres:' + CodificarComponenteURL(ObtenerClavePostgres('')) +
              '@localhost:' + ObtenerPuertoPostgres('') + '/' + ObtenerNombreBDLocal('');
  NL := #13#10;

  TextoEnv :=
    '# Configuracion del Sistema de Gestion para Tienda de Indumentaria' + NL +
    '# Modo de base de datos: "local" o "nube" (en modo nube usa Supabase y replica en local)' + NL +
    'MODO_BD=local' + NL +
    NL +
    '# Conexion a PostgreSQL local (instalada siempre en la PC)' + NL +
    'URL_BD_LOCAL=' + UrlLocal + NL +
    NL +
    '# Conexion a PostgreSQL en Supabase (solo requerido cuando MODO_BD=nube)' + NL +
    'URL_BD_NUBE=' + NL +
    NL +
    '# Nivel de registro (DEBUG, INFO, WARNING, ERROR, CRITICAL)' + NL +
    'NIVEL_LOG=INFO' + NL +
    NL +
    '# Integracion con ARCA (entorno de homologacion / modo prueba)' + NL +
    'ARCA_ENTORNO=homologacion' + NL +
    'ARCA_HABILITAR_PRODUCCION=false' + NL +
    'ARCA_CUIT=' + NL +
    'ARCA_PUNTO_VENTA=1' + NL +
    'ARCA_RUTA_CERTIFICADO=certificados/arca_homologacion.crt' + NL +
    'ARCA_RUTA_CLAVE_PRIVADA=certificados/arca_homologacion.key' + NL +
    'ARCA_MONTO_TOPE_SIN_IDENTIFICAR=10000000.00' + NL +
    NL +
    '# Datos del comercio para impresion de comprobantes' + NL +
    'COMERCIO_NOMBRE=TIENDA DE INDUMENTARIA' + NL +
    'COMERCIO_RAZON_SOCIAL=Tienda de Indumentaria S.R.L.' + NL +
    'COMERCIO_CUIT=30-00000000-0' + NL +
    'COMERCIO_DOMICILIO=Local Comercial' + NL +
    'COMERCIO_CONDICION_IVA=IVA Responsable Inscripto' + NL +
    'COMERCIO_INGRESOS_BRUTOS=' + NL +
    'COMERCIO_INICIO_ACTIVIDADES=' + NL +
    'COMERCIO_LEYENDA_PIE=Gracias por su compra - Cambios con etiqueta y comprobante' + NL +
    NL +
    '# Impresora termica ESC/POS (rollo 80 mm / 48 columnas; modo: "simulacion", "windows", "usb" o "red")' + NL +
    'IMPRESORA_MODO=usb' + NL +
    'IMPRESORA_WINDOWS_NOMBRE=' + NL +
    'IMPRESORA_USB_ID_VENDOR=0x0483' + NL +
    'IMPRESORA_USB_ID_PRODUCT=0x5720' + NL +
    'IMPRESORA_USB_IN_EP=0x81' + NL +
    'IMPRESORA_USB_OUT_EP=0x01' + NL +
    'IMPRESORA_RED_HOST=' + NL +
    'IMPRESORA_RED_PUERTO=9100' + NL +
    'IMPRESORA_ANCHO_COLUMNAS=48' + NL;

  if not SaveStringToFile(RutaEnv, TextoEnv, False) then
    Log('ERROR: No se pudo escribir el archivo .env inicial en ' + RutaEnv)
  else
    Log('Archivo .env inicial generado en ' + RutaEnv);
end;

procedure InstalarPostgresYValidar();
var
  RutaPg: String;
  ParametrosPg: String;
  CodigoSalida: Integer;
begin
  if not DebeInstalarPostgresLocal() then
  begin
    Log('PostgreSQL local ya esta registrado; se omite la instalacion desatendida.');
    Exit;
  end;

  WizardForm.StatusLabel.Caption := 'Instalando servidor de base de datos PostgreSQL local...';
  RutaPg := ExpandConstant('{tmp}\postgresql-16-windows-x64.exe');
  ParametrosPg := '--mode unattended --unattendedmodeui minimal --superpassword "' +
                  ObtenerClavePostgres('') +
                  '" --servicename "postgresql-x64-16" --serverport ' +
                  ObtenerPuertoPostgres('');

  if (not Exec(RutaPg, ParametrosPg, '', SW_HIDE, ewWaitUntilTerminated, CodigoSalida)) or
     (CodigoSalida <> 0) then
  begin
    Log('ERROR: Instalacion de PostgreSQL local fallo con codigo ' + IntToStr(CodigoSalida));
    MsgBox(
      'No se pudo instalar PostgreSQL 16 local de forma desatendida (codigo ' + IntToStr(CodigoSalida) + ').' + #13#10 + #13#10 +
      'Verifique que el puerto ' + ObtenerPuertoPostgres('') + ' no este ocupado y que el antivirus no haya bloqueado el instalador.',
      mbError,
      MB_OK
    );
  end;
end;

procedure InicializarBaseDatosYValidar();
var
  RutaExe: String;
  RutaEnv: String;
  RutaLogs: String;
  ParametrosInit: String;
  CodigoSalida: Integer;
begin
  WizardForm.StatusLabel.Caption := 'Creando la base de datos local y aplicando las migraciones del esquema...';
  RutaExe := ExpandConstant('{app}\{#EjecutableApp}');
  RutaEnv := ExpandConstant('{commonappdata}\{#NombreCortoApp}\.env');
  RutaLogs := ExpandConstant('{commonappdata}\{#NombreCortoApp}\logs\sistema_indumentaria.log');
  ParametrosInit := '--env "' + RutaEnv + '" --inicializar-bd';

  if (not Exec(RutaExe, ParametrosInit, '', SW_HIDE, ewWaitUntilTerminated, CodigoSalida)) or
     (CodigoSalida <> 0) then
  begin
    Log('ERROR: --inicializar-bd fallo con codigo ' + IntToStr(CodigoSalida));
    MsgBox(
      'La inicializacion de la base de datos local (--inicializar-bd) fallo con codigo ' + IntToStr(CodigoSalida) + '.' + #13#10 + #13#10 +
      'Causas frecuentes:' + #13#10 +
      '- PostgreSQL ya estaba instalado con otra clave o puerto distinto al configurado en ' + RutaEnv + '.' + #13#10 +
      '- El servicio PostgreSQL no se encuentra iniciado.' + #13#10 + #13#10 +
      'Revise el archivo de registro en: ' + RutaLogs,
      mbError,
      MB_OK
    );
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    GenerarArchivoEnvInicial();
    InstalarPostgresYValidar();
    InicializarBaseDatosYValidar();
  end;
end;
