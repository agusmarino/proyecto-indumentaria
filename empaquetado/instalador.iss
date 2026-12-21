; Script de Inno Setup 6 para el Sistema de Gestion de Tienda de Indumentaria
; Empaqueta SistemaIndumentaria.exe (--onedir), instala PostgreSQL 16 local de forma
; desatendida si no existe una instancia activa, genera %ProgramData%\SistemaIndumentaria\.env
; y crea la base de datos local aplicando todas las migraciones de Alembic.

#define NombreApp "Sistema de Gestion - Tienda de Indumentaria"
#define NombreCortoApp "SistemaIndumentaria"
#define VersionApp "0.1.0"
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
OutputBaseFilename=InstaladorSistemaIndumentaria
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#EjecutableApp}

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "driverimpresora"; Description: "Configurar driver USB (WinUSB) para impresora termica SPRT"; GroupDescription: "Dispositivos adicionales:"; Flags: checkedonce

[Dirs]
Name: "{commonappdata}\{#NombreCortoApp}"; Permissions: users-modify
Name: "{commonappdata}\{#NombreCortoApp}\logs"; Permissions: users-modify
Name: "{commonappdata}\{#NombreCortoApp}\certificados"; Permissions: users-modify
Name: "{app}\herramientas"; Permissions: users-modify
Name: "{app}\redist"; Permissions: users-modify

[Files]
; Binarios de la aplicacion generados por PyInstaller (--onedir)
Source: "{#RutaDistExe}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Herramientas de configuracion de dispositivos
Source: "instalar_driver_impresora.ps1"; DestDir: "{app}\herramientas"; Flags: ignoreversion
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
Name: "{autoprograms}\Configurar Impresora Termica USB"; Filename: "powershell.exe"; \
    Parameters: "-ExecutionPolicy Bypass -File ""{app}\herramientas\instalar_driver_impresora.ps1"""; \
    IconFilename: "{app}\{#EjecutableApp}"
Name: "{autodesktop}\{#NombreApp}"; Filename: "{app}\{#EjecutableApp}"; Tasks: desktopicon

[Run]
; 1. Instalar PostgreSQL local en modo desatendido (si aun no esta instalado)
Filename: "{tmp}\postgresql-16-windows-x64.exe"; \
    Parameters: "--mode unattended --unattendedmodeui minimal --superpassword ""{code:ObtenerClavePostgres}"" --servicename ""postgresql-x64-16"" --serverport {code:ObtenerPuertoPostgres}"; \
    StatusMsg: "Instalando servidor de base de datos PostgreSQL local..."; \
    Flags: waituntilterminated runhidden; \
    Check: DebeInstalarPostgresLocal

; 2. Crear la base de datos local (indumentaria_local) y aplicar migraciones de Alembic
Filename: "{app}\{#EjecutableApp}"; \
    Parameters: "--env ""{commonappdata}\{#NombreCortoApp}\.env"" --inicializar-bd"; \
    StatusMsg: "Creando la base de datos local y aplicando las migraciones del esquema..."; \
    Flags: waituntilterminated runhidden

; 3. Configurar driver USB e impresora termica si la tarea fue seleccionada
Filename: "powershell.exe"; \
    Parameters: "-ExecutionPolicy Bypass -File ""{app}\herramientas\instalar_driver_impresora.ps1"" -Silencioso"; \
    StatusMsg: "Configurando driver USB para impresora termica SPRT..."; \
    Flags: waituntilterminated runhidden; \
    Tasks: driverimpresora

; 4. Opcion para iniciar el sistema al finalizar el asistente
Filename: "{app}\{#EjecutableApp}"; \
    Description: "Iniciar {#NombreApp}"; \
    Flags: nowait postinstall skipifsilent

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

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = PaginaConfigBD.ID then
  begin
    if Trim(PaginaConfigBD.Values[0]) = '' then
    begin
      MsgBox('Debe indicar un puerto para PostgreSQL local (ej. 5432).', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Trim(PaginaConfigBD.Values[1]) = '' then
    begin
      MsgBox('Debe indicar el nombre de la base de datos local.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Length(Trim(PaginaConfigBD.Values[2])) < 8 then
    begin
      MsgBox('La clave de PostgreSQL local debe tener al menos 8 caracteres.', mbError, MB_OK);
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
  Contenido: TStringList;
  UrlLocal: String;
begin
  DirDatos := ExpandConstant('{commonappdata}\{#NombreCortoApp}');
  RutaEnv := DirDatos + '\.env';

  if FileExists(RutaEnv) then
  begin
    Log('El archivo .env ya existe en ' + RutaEnv + '; se conserva la configuracion existente.');
    Exit;
  end;

  UrlLocal := 'postgresql+psycopg://postgres:' + ObtenerClavePostgres('') +
              '@localhost:' + ObtenerPuertoPostgres('') + '/' + ObtenerNombreBDLocal('');

  Contenido := TStringList.Create;
  try
    Contenido.Add('# Configuracion del Sistema de Gestion para Tienda de Indumentaria');
    Contenido.Add('# Modo de base de datos: "local" o "nube" (en modo nube usa Supabase y replica en local)');
    Contenido.Add('MODO_BD=local');
    Contenido.Add('');
    Contenido.Add('# Conexion a PostgreSQL local (instalada siempre en la PC)');
    Contenido.Add('URL_BD_LOCAL=' + UrlLocal);
    Contenido.Add('');
    Contenido.Add('# Conexion a PostgreSQL en Supabase (solo requerido cuando MODO_BD=nube)');
    Contenido.Add('URL_BD_NUBE=');
    Contenido.Add('');
    Contenido.Add('# Nivel de registro (DEBUG, INFO, WARNING, ERROR, CRITICAL)');
    Contenido.Add('NIVEL_LOG=INFO');
    Contenido.Add('');
    Contenido.Add('# Integracion con ARCA (entorno de homologacion / modo prueba)');
    Contenido.Add('ARCA_ENTORNO=homologacion');
    Contenido.Add('ARCA_HABILITAR_PRODUCCION=false');
    Contenido.Add('ARCA_CUIT=');
    Contenido.Add('ARCA_PUNTO_VENTA=1');
    Contenido.Add('ARCA_RUTA_CERTIFICADO=certificados/arca_homologacion.crt');
    Contenido.Add('ARCA_RUTA_CLAVE_PRIVADA=certificados/arca_homologacion.key');
    Contenido.Add('ARCA_MONTO_TOPE_SIN_IDENTIFICAR=');
    Contenido.Add('');
    Contenido.Add('# Datos del comercio para impresion de comprobantes');
    Contenido.Add('COMERCIO_NOMBRE=TIENDA DE INDUMENTARIA');
    Contenido.Add('COMERCIO_RAZON_SOCIAL=Tienda de Indumentaria S.R.L.');
    Contenido.Add('COMERCIO_CUIT=30-00000000-0');
    Contenido.Add('COMERCIO_DOMICILIO=Local Comercial');
    Contenido.Add('COMERCIO_CONDICION_IVA=IVA Responsable Inscripto');
    Contenido.Add('COMERCIO_LEYENDA_PIE=Gracias por su compra - Cambios con etiqueta y comprobante');
    Contenido.Add('');
    Contenido.Add('# Impresora termica ESC/POS (rollo 80 mm / 48 columnas; modo: "simulacion", "usb" o "red")');
    Contenido.Add('IMPRESORA_MODO=usb');
    Contenido.Add('IMPRESORA_USB_ID_VENDOR=0x0483');
    Contenido.Add('IMPRESORA_USB_ID_PRODUCT=0x5720');
    Contenido.Add('IMPRESORA_USB_IN_EP=0x81');
    Contenido.Add('IMPRESORA_USB_OUT_EP=0x01');
    Contenido.Add('IMPRESORA_RED_HOST=');
    Contenido.Add('IMPRESORA_RED_PUERTO=9100');
    Contenido.Add('IMPRESORA_ANCHO_COLUMNAS=48');

    Contenido.SaveToFile(RutaEnv);
    Log('Archivo .env inicial generado en ' + RutaEnv);
  finally
    Contenido.Free;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    GenerarArchivoEnvInicial();
  end;
end;
