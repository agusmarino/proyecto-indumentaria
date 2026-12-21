# Guía de Empaquetado, Instalación y Verificación en Windows 10

Esta guía documenta cómo generar el ejecutable `SistemaIndumentaria.exe` (con Python `3.12` incluido), compilar el instalador `InstaladorSistemaIndumentaria.exe` (que incluye PostgreSQL local) y verificar la instalación en una PC con Windows 10 limpia.

---

## 1. Herramientas seleccionadas (Costo y Licencia)

| Herramienta | Función | Costo | Licencia |
| --- | --- | --- | --- |
| **PyInstaller** (`--onedir`) | Empaquetado de Python 3.12 + dependencias en `.exe` | Gratuito (\$0) | GPLv2 con excepción de bootloader (permite uso comercial sin liberar código propio) |
| **Inno Setup 6** | Generación del instalador `InstaladorSistemaIndumentaria.exe` | Gratuito (\$0) | Licencia permisiva propia tipo BSD (apta para uso comercial) |
| **PostgreSQL 16 (EnterpriseDB)** | Motor de base de datos relacional local | Gratuito (\$0) | PostgreSQL License (permisiva tipo BSD/MIT) |
| **PySide6 (Qt6)** | Interfaz gráfica (`QtCore`, `QtGui`, `QtWidgets`) | Gratuito (\$0) | LGPLv3 (vinculación dinámica en carpeta `--onedir`) |

---

## 2. Construcción en máquina de desarrollo (Windows)

### 2.1 Prerrequisitos de compilación
1. **Python 3.12 o superior (64 bits)** instalado en Windows y disponible en el `PATH`.
2. **Inno Setup 6** instalado en `C:\Program Files (x86)\Inno Setup 6\ISCC.exe` (o en el `PATH`).
3. Descargar el instalador oficial de **PostgreSQL 16 para Windows x86-64** (EnterpriseDB) y copiarlo en:
   ```text
   empaquetado\redist\postgresql-16-windows-x64.exe
   ```
4. *(Opcional)* Para automatizar el driver USB de la impresora térmica durante la instalación, copiar `wdi-simple.exe` o `zadig.exe` en `empaquetado\redist\` (ver [empaquetado/redist/README.md](../empaquetado/redist/README.md)).

### 2.2 Generar el `.exe` y el instalador
Abrir PowerShell en la raíz del repositorio y ejecutar:

```powershell
# 1. Construir únicamente el ejecutable (dist\SistemaIndumentaria\SistemaIndumentaria.exe)
.\empaquetado\construir_exe.ps1

# 2. Construir el ejecutable y compilar el instalador completo (dist\InstaladorSistemaIndumentaria.exe)
.\empaquetado\construir_instalador.ps1
```

---

## 3. Qué hace el instalador en la PC del local (Windows 10)

Al ejecutar `dist\InstaladorSistemaIndumentaria.exe` como Administrador en la PC del local:

1. **Instala la aplicación** en `C:\Program Files\SistemaIndumentaria\SistemaIndumentaria.exe` (con el intérprete de Python y todas las librerías incluidas, sin requerir Python instalado en la PC) y copia las herramientas de impresora en `herramientas\` (y `redist\` si se incluyeron).
2. **Crea el directorio de datos** en `C:\ProgramData\SistemaIndumentaria\` con subcarpetas `logs\` y `certificados\`.
3. **Solicita los parámetros de PostgreSQL local**: puerto (`5432`), nombre de base de datos (`indumentaria_local`) y clave de superusuario (`indumentaria_pg_local` por defecto, mínimo 8 caracteres).
4. **Instala PostgreSQL 16 local** en modo desatendido (`--mode unattended`) si la PC aún no cuenta con un servicio registrado de PostgreSQL (`postgresql-x64-16`, `15` o `14`).
5. **Genera el archivo `.env` inicial** en `C:\ProgramData\SistemaIndumentaria\.env` (si no existía previamente) con `MODO_BD=local`, `URL_BD_LOCAL` apuntando a la base configurada, parámetros iniciales de ARCA (`homologacion`), datos base del comercio e identificadores USB por defecto para impresora SPRT (`0x0483` / `0x5720`).
6. **Crea la base de datos y aplica las migraciones**: ejecuta automáticamente:
   ```powershell
   "C:\Program Files\SistemaIndumentaria\SistemaIndumentaria.exe" --env "C:\ProgramData\SistemaIndumentaria\.env" --inicializar-bd
   ```
   Lo cual crea la base `indumentaria_local` y ejecuta todas las migraciones de **Alembic** hasta `head`.
7. **Configura el driver USB de la impresora** (si se deja marcada la tarea *Configurar driver USB (WinUSB) para impresora térmica SPRT*) y crea los accesos directos en el Menú Inicio (`Sistema de Gestión - Tienda de Indumentaria`, `Configuracion de SistemaIndumentaria` y `Configurar Impresora Termica USB`).

---

## 4. Configuración de modo Local o Nube, Datos del Comercio y Primer Inicio

- **Elección de modo (`local` o `nube`)**:
  - Por defecto el sistema queda configurado con `MODO_BD=local`.
  - Para operar en modo nube (Supabase como base principal y PostgreSQL local como respaldo de doble escritura), editar `C:\ProgramData\SistemaIndumentaria\.env`:
    ```ini
    MODO_BD=nube
    URL_BD_NUBE=postgresql+psycopg://postgres:<clave>@<host-supabase>:5432/postgres
    ```
    Al iniciar la aplicación (o ejecutando `SistemaIndumentaria.exe --env "C:\ProgramData\SistemaIndumentaria\.env" --migrar`), se aplican automáticamente las migraciones pendientes sobre la base en la nube y se sincronizan los usuarios.
- **Primer inicio y alta del primer Administrador**:
  - Al abrir **Sistema de Gestión - Tienda de Indumentaria** por primera vez, el sistema detecta que aún no existen usuarios registrados y abre directamente la pestaña **"Primer Administrador"** en el diálogo de inicio de sesión para dar de alta la cuenta inicial de Administrador.
- **Configuración desde la interfaz gráfica (ARCA, tickets e impresora)**:
  - Una vez dentro del sistema como Administrador, desde la pantalla **Configuración del Sistema** se pueden editar los datos fiscales/comerciales para los tickets, configurar los parámetros USB de la ticketera y cargar los certificados `.crt` y `.key` de ARCA (el sistema los copia a `C:\ProgramData\SistemaIndumentaria\certificados\` y actualiza el `.env` automáticamente).

---

## 5. Verificación en una PC con Windows 10 limpia

Luego de ejecutar `InstaladorSistemaIndumentaria.exe` en una instalación limpia de Windows 10, correr el script de verificación:

```powershell
.\empaquetado\verificar_instalacion_win10.ps1
```

El script comprueba:
1. La presencia de `C:\Program Files\SistemaIndumentaria\SistemaIndumentaria.exe`.
2. La existencia de `C:\ProgramData\SistemaIndumentaria\.env`, `logs\` y `certificados\`.
3. Que el servicio de Windows `postgresql*` esté en estado `Running`.
4. Que `SistemaIndumentaria.exe --verificar-entorno` devuelva código `0` (confirmando conexión a PostgreSQL local y tablas migradas con Alembic).

---

## 6. Configuración de la Impresora Térmica USB en Windows 10

Para utilizar la impresora térmica USB (protocolo ESC/POS) en Windows 10:

### 6.1 Identificadores de Hardware (permanecen idénticos)
Los identificadores del chip USB son propios del hardware de la impresora:
* `IMPRESORA_USB_ID_VENDOR=0x0483`
* `IMPRESORA_USB_ID_PRODUCT=0x5720`
* `IMPRESORA_USB_IN_EP=0x81`
* `IMPRESORA_USB_OUT_EP=0x01`
* `IMPRESORA_ANCHO_COLUMNAS=48`

Estos valores quedan preconfigurados automáticamente en `C:\ProgramData\SistemaIndumentaria\.env` al instalar la aplicación (y pueden ajustarse desde la pantalla **Configuración del Sistema** dentro del programa si se utiliza otro modelo de impresora).

### 6.2 Automatización al instalar el programa
El instalador `InstaladorSistemaIndumentaria.exe` y el repositorio incluyen la automatización completa:
* **Tarea en el asistente de instalación:** Incluye la opción marcada por defecto `Configurar driver USB (WinUSB) para impresora térmica SPRT`.
* **Script de automatización:** [`empaquetado/instalar_driver_impresora.ps1`](../empaquetado/instalar_driver_impresora.ps1):
  1. Detecta si la impresora (`0483:5720`) está conectada.
  2. Si se distribuye `wdi-simple.exe` (de `libwdi`), instala el driver WinUSB de forma 100% silenciosa y desatendida.
  3. Si se utiliza `zadig.exe`, genera automáticamente el archivo `zadig.ini` preseleccionando el dispositivo y el driver WinUSB para que el usuario solo deba hacer un clic.
  4. Asegura que el archivo `C:\ProgramData\SistemaIndumentaria\.env` tenga registrados los valores correctos de la impresora.
* **Acceso directo en el menú Inicio:** Se crea el acceso `Configurar Impresora Térmica USB` para que el administrador pueda volver a correr el script en cualquier momento si la impresora se conecta luego de haber instalado el sistema.

### 6.3 Configuración manual (alternativa con Zadig)
Si no se utiliza el script automatizado:
1. Conectar la impresora térmica por USB y encenderla.
2. Descargar la herramienta gratuita [Zadig](https://zadig.akeo.ie/).
3. Abrir Zadig, ir al menú **Options** y tildar **List All Devices**.
4. En el desplegable, seleccionar la impresora (aparecerá como `SPRT Printer` o dispositivo STMicroelectronics con Vendor ID `0483` y Product ID `5720`).
5. En el selector de driver destino, elegir **WinUSB** (o **libusbK**) y presionar el botón **Replace Driver** (o **Install Driver**).
6. Una vez completado, la aplicación enviará directamente los comandos ESC/POS y cortes de papel sin intermediación del spooler de Windows.
