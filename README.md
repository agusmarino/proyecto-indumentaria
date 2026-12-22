# Sistema de Gestión para Tienda de Indumentaria

[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)
[![UI](https://img.shields.io/badge/GUI-PySide6%20(Qt6)-green.svg)](https://doc.qt.io/qtforpython-6/)
[![Database](https://img.shields.io/badge/Database-PostgreSQL%2016-336791.svg)](https://www.postgresql.org/)
[![ORM](https://img.shields.io/badge/ORM-SQLAlchemy%202.0%20%7C%20Alembic-red.svg)](https://www.sqlalchemy.org/)
[![AFIP/ARCA](https://img.shields.io/badge/Facturaci%C3%B3n-ARCA%20Homologaci%C3%B3n-purple.svg)](https://www.afip.gob.ar/)
[![Packaging](https://img.shields.io/badge/Windows-PyInstaller%20%2B%20Inno%20Setup-0078D6.svg)](https://jrsoftware.org/isinfo.php)

Aplicación de escritorio integral diseñada para puntos de venta (POS), control de stock por talle, administración de caja, facturación electrónica con **ARCA** (ex-AFIP), cambios de mercadería, anulación de ventas, promociones con cuotas e informes analíticos para tiendas minoristas de indumentaria.

El sistema está optimizado para funcionar en **Windows 10** en el local comercial (como ejecutable `.exe` independiente que incluye el intérprete y puede instalar automáticamente PostgreSQL local), garantizando continuidad operativa mediante arquitectura de **doble persistencia** y tolerancia a caídas de conectividad.

---

## Tabla de Contenidos

1. [Descripción y Alcance](#descripción-y-alcance)
2. [Características Principales](#características-principales)
3. [Arquitectura del Sistema](#arquitectura-del-sistema)
4. [Reglas de Negocio Clave](#reglas-de-negocio-clave)
5. [Estructura del Repositorio](#estructura-del-repositorio)
6. [Instructivo de Instalación y Puesta en Marcha](#instructivo-de-instalación-y-puesta-en-marcha)
   - [Opción A: Instalación en Windows 10 para Usuario Final (Producción)](#opción-a-instalación-en-windows-10-para-usuario-final-producción)
   - [Opción B: Instalación para Desarrolladores (Windows, Linux, macOS)](#opción-b-instalación-para-desarrolladores-windows-linux-macos)
   - [Opción C: Construcción del Ejecutable e Instalador (Build)](#opción-c-construcción-del-ejecutable-e-instalador-build)
   - [Opción D: Despliegue Rápido con Docker y Docker Compose (Multiplataforma)](#opción-d-despliegue-rápido-con-docker-y-docker-compose-multiplataforma)
7. [Referencia de Configuración (.env)](#referencia-de-configuración-env)
8. [Uso del Sistema y Comandos CLI](#uso-del-sistema-y-comandos-cli)
9. [Integración Fiscal con ARCA](#integración-fiscal-con-arca)
10. [Hardware y Periféricos](#hardware-y-periféricos)
11. [Ejecución de Pruebas Automatizadas](#ejecución-de-pruebas-automatizadas)
12. [Documentación Complementaria](#documentación-complementaria)

---

## Descripción y Alcance

Este software resuelve de extremo a extremo las necesidades de gestión operativa y comercial de un local de indumentaria:
- **Punto de Venta (POS)** ágil mediante lector de códigos de barras USB o teclado.
- **Stock exacto por variante** (cada código identifica de forma unívoca un artículo y un talle específico).
- **Emisión de comprobantes**: Factura B electrónica autorizada con CAE ante ARCA (consumidor final) y Ticket No Fiscal.
- **Gestión estricta de cambios**: políticas comerciales automáticas, notas de crédito fiscales y actualización inmediata de existencias.
- **Doble esquema de base de datos**: operación puramente local o sincronizada en la nube (PostgreSQL / Supabase) con respaldo local continuo y cola de reintentos diferida (`cola_sincronizacion`).
- **Control de accesos y seguridad**: roles de usuario (`Administrador` y `Vendedor`) con validación tanto en la interfaz gráfica como en las capas lógicas del sistema.

---

## Características Principales

### 1. Ventas y Cobros Múltiples (CU 6.1)
- Carga de artículos por lector de barras (interceptor HID transparente) o ingreso manual.
- Pagos combinados: Efectivo, Débito, Crédito, QR / Transferencia electrónica y Crédito en Cuotas.
- Edición de precio unitario o descuentos porcentuales por ítem en la venta sin alterar los precios del catálogo maestro.
- Selección de comprobante: **Factura B** o **Ticket No Fiscal**.
- Manejo de contingencias ARCA: si los servidores fiscales no responden durante la venta, el sistema permite reintentar la comunicación, emitir ticket no fiscal de contingencia o cancelar la transacción sin inconsistencias.

### 2. Cambios de Mercadería (CU 6.2)
- El saldo a favor otorgado corresponde al **precio actual de lista** de la prenda devuelta (protegiendo el poder de compra del cliente ante inflación).
- El saldo debe utilizarse en el acto en prendas de igual o mayor valor; no se permite devolución de efectivo ni saldos a favor pendientes.
- Si la venta de origen fue emitida con Factura B, se genera automáticamente una **Nota de Crédito B** electrónica por el valor original facturado de la prenda devuelta.
- Reingreso de stock (+1) de la prenda entregada y descuento de la nueva prenda llevada.
- Registro antifraude para impedir un segundo cambio sobre prendas previamente cambiadas.

### 3. Anulación de Ventas (CU 6.10)
- Exclusivo para el rol `Administrador` y con jornada de caja abierta.
- Reintegro inteligente de stock (omite reponer artículos que ya hayan sido devueltos en cambios previos).
- Si la venta poseía Factura B, emite la Nota de Crédito B global correspondiente ante ARCA.
- El monto se deduce de la jornada de caja activa sin egreso físico de efectivo.

### 4. Gestión de Caja y Arqueo (CU 6.3 y 6.4)
- Apertura de jornada con o sin fondo inicial de cambio.
- Bloqueo preventivo de cierre si hay operaciones de cobro o cambio en curso.
- Cierre y arqueo ciego o guiado por medio de pago (Efectivo, Débito, Crédito 1 pago, QR y Transferencia).
- Detección y registro automático de diferencias (sobrantes y faltantes) con resumen para impresión.

### 5. Catálogo e Importación Masiva (CU 6.5, 6.6 y 6.7)
- Artículos con descripción, código único, talle, precio y estado (activo/inactivo).
- **Procesador de colecciones independiente**: lee catálogos de proveedores en archivos de **ancho fijo** (`.txt`) y delimitados (`.csv` separados por `,`, `;`, tabulador o `|`, con soporte para sinónimos de columnas).
- Validación línea por línea con informe granular de inconsistencias sintácticas o de negocio.
- Desactivación lógica: los artículos nunca se eliminan físicamente de la base de datos para preservar el historial contable; desactivar un producto fija automáticamente su stock en 0.

### 6. Control de Stock y Recepción (CU 6.8 y 6.9)
- Ajustes manuales auditables (rotura, pérdida, ajuste por conteo de inventario o carga inicial).
- Recepción de mercadería con registro de remito o boleta de proveedor, previniendo duplicación de comprobantes de ingreso.
- Alta y reactivación de productos "al vuelo" durante la recepción de mercadería.

### 7. Promociones y Planes en Cuotas (CU 6.11 y 6.14)
- Planes de pago con tarjeta en **2, 3, 4 y 6 cuotas**.
- Recargos e intereses configurables por plan y rango de vigencia de fechas.
- Conservación histórica: la modificación o desactivación de una promoción no altera las ventas o cálculos previos.

### 8. Informes Gerenciales (CU 6.12)
- Consultas exclusivas para `Administrador`.
- Reporte diario de la jornada activa o jornadas cerradas.
- Reporte semanal consolidado (lunes a domingo).
- Reporte mensual con métricas globales, desglose de ventas por medio de pago, volumen de cambios y notas de crédito emitidas.

---

## Arquitectura del Sistema

El software sigue los principios de diseño de **Clean Architecture** y puertos/adaptadores, formalizados en `docs/modelado-uml.md`:

```text
                             ┌───────────────────────────────────────┐
                             │       Interfaz de Usuario (ui)        │
                             │  (PySide6 / Qt6 - Multiplataforma)    │
                             └───────────────────┬───────────────────┘
                                                 │ Usa protocolos de Lógica
                                                 ▼
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                   Lógica de Negocio (logica)                                           │
│  ┌───────────────┐  ┌────────────┐  ┌───────────┐  ┌───────────┐  ┌───────────────┐  ┌──────────────┐  │
│  │   Usuarios    │  │  Catálogo  │  │   Stock   │  │   Ventas  │  │     Caja      │  │   Informes   │  │
│  └───────────────┘  └──────┬─────┘  └─────▲─────┘  └─────┬─────┘  └───────────────┘  └──────────────┘  │
└────────────────────────────┼──────────────┼──────────────┼─────────────────────────────────────────────┘
                             │              │              │
              ┌──────────────┴───┐          │              ├──────────────────────┐
              ▼                  │          │              ▼                      ▼
┌───────────────────────────┐    │          │    ┌───────────────────┐  ┌────────────────────┐
│ Importación de Archivos   │    │          │    │ Integración ARCA  │  │ Impresión Térmica  │
│ (.csv y Ancho Fijo .txt)  │    │          │    │ (WSAA + WSFEv1)   │  │ (python-escpos USB)│
└───────────────────────────┘    │          │    └─────────┬─────────┘  └────────────────────┘
                                 │          │              │
                                 │          │              │ SOAP / HTTPS
                                 │          │              ▼
                                 │          │    ┌───────────────────┐
                                 │          │    │ Servidores ARCA   │
                                 │          │    │(Homologación/Prod)│
                                 │          │    └───────────────────┘
                                 ▼          ▼
                             ┌───────────────────────────────────────┐
                             │       Acceso a Datos (acceso_datos)   │
                             │   (SQLAlchemy 2.0 / Alembic / psycopg)│
                             └───────────────────┬───────────────────┘
                                                 │
                        ┌────────────────────────┴────────────────────────┐
                        ▼                                                 ▼
            ┌───────────────────────┐                         ┌───────────────────────┐
            │   PostgreSQL Local    │                         │  PostgreSQL Nube      │
            │   (PC del Local)      │◄─────── Doble ──────────┤  (Supabase DB)        │
            │                       │        Escritura        │                       │
            └───────────────────────┘                         └───────────────────────┘
```

### Contratos e Interfaces (`typing.Protocol`)
Cada subsistema está aislado tras interfaces formales verificables en tiempo de ejecución (`@runtime_checkable`):
- `GestionUsuarios`, `GestionCatalogo`, `AltaProductoCatalogo`, `GestionStock`, `GestionVentas`, `GestionCaja`, `ConsultaInformes`.
- `Persistencia`, `BaseDeDatosLocal`, `BaseDeDatosNube`.
- `EmisionComprobantes`, `ServiciosWebARCA`.
- `AnalisisArchivos`, `Impresion`, `DispositivoEscpos`.

### Estrategia de Persistencia Híbrida (Doble Escritura)
- **Modo `local`**: Lecturas y escrituras se efectúan contra el motor PostgreSQL local.
- **Modo `nube`**: Las lecturas prioritarias se hacen en la base en la nube (Supabase). Todas las operaciones de escritura se ejecutan de forma concurrente en ambas bases. Si la conexión a la nube falla, la operación se confirma en la base local y se encola en `cola_sincronizacion` para replicarse cuando se restablezca el enlace.

---

## Reglas de Negocio Clave

1. **Unicidad de Código y Talle**: El código de barras identifica de forma única la combinación producto-talle. El stock se gestiona a nivel de código.
2. **Prohibición de Venta sin Stock**: No es posible concretar una venta si la cantidad solicitada excede el stock disponible (stock $\le 0$ o insuficiente).
3. **Soft-Delete (Desactivación)**: Ni los productos ni los usuarios se borran de la base de datos. Se marcan como inactivos. Al desactivar un producto, su stock pasa inmediatamente a 0.
4. **Comprobantes y Régimen Fiscal**: El comercio opera por defecto como Responsable Inscripto (configurable vía `COMERCIO_CONDICION_IVA`) emitiendo Factura B a consumidor final o Ticket No Fiscal. Los montos que superen el tope legal sin identificar (`ARCA_MONTO_TOPE_SIN_IDENTIFICAR`, si está configurado) exigen DNI o CUIT del comprador.
5. **Políticas de Cambio**:
   - Saldo a favor = precio de lista del producto al momento del cambio.
   - Debe utilizarse en su totalidad en una nueva compra en el mismo acto.
   - No se entrega dinero en efectivo ni se genera saldo deudor a favor del cliente.
   - Si la venta original tenía Factura B, se emite Nota de Crédito B por el valor histórico facturado de esa prenda devuelta.
6. **Políticas de Anulación**: Operación restringida exclusivamente a Administradores con la jornada de caja abierta. Se restituye el stock (omitiendo ítems devueltos en cambios) y se impacta como importe negativo en la caja. No se devuelven fondos en efectivo.
7. **Matriz de Permisos por Rol**:
   - `Vendedor`: Acceso a Ventas, Consultas de stock/precios, Cambios de mercadería, Apertura y Cierre de su propia caja.
   - `Administrador`: Acceso irrestricto a todas las pantallas, más Catálogo, Ajustes de Stock, Recepción de Remitos, Importación masiva, Anulaciones, Promociones, Gestión de Usuarios, Configuración del Sistema (comercio, impresora y ARCA) e Informes analíticos.

---

## Estructura del Repositorio

```text
.
├── .github/workflows/ci.yml        # Pipeline de CI (Ruff, Mypy y Pytest con PostgreSQL)
├── acceso_datos/                   # Capa de persistencia, ORM y migraciones
│   ├── migraciones/                # Entorno y versiones de Alembic (0001_esquema_inicial.py)
│   ├── modelos.py                  # Modelos relacionales SQLAlchemy (14 tablas con CHECKs)
│   ├── motor.py                    # Motores de base de datos local y nube
│   ├── persistencia.py             # ServicioPersistencia (doble escritura y sincronización)
│   └── protocolo.py                # Protocolos BaseDeDatosLocal, BaseDeDatosNube, Persistencia
├── configuracion/                  # Lectura y escritura de variables de entorno (.env)
│   ├── ajustes.py                  # Dataclass Configuracion, parsing USB, rutas y persistencia en .env
│   └── registro.py                 # Configuración de logs rotativos y consola
├── docker/                         # Scripts de inicialización de BD y entrypoint noVNC
├── docs/                           # Documentación técnica y de negocio
│   ├── casos-de-uso.md             # Casos de uso Fully Dressed (Cockburn)
│   ├── modelado-uml.md             # Especificación UML 2.5.1 (Componentes y Despliegue)
│   ├── guia-empaquetado-instalacion-win10.md # Guía operativa para Windows 10
│   ├── prueba-manual-arca-homologacion.md    # Procedimiento de prueba real contra ARCA
│   └── diagramas/                  # Diagramas de arquitectura en SVG y PNG
├── empaquetado/                    # Herramientas de empaquetado e instalación Windows
│   ├── construir_exe.ps1           # Script PowerShell para compilar dist\SistemaIndumentaria\
│   ├── construir_instalador.ps1    # Script PowerShell para compilar con Inno Setup
│   ├── instalador.iss              # Script fuente de Inno Setup 6
│   ├── instalar_driver_impresora.ps1 # Automatización del driver WinUSB para impresora SPRT
│   ├── verificar_instalacion_win10.ps1 # Script de verificación post-instalación
│   └── redist/                     # Ubicación de PostgreSQL 16 y herramientas WinUSB (wdi-simple/zadig)
├── importacion/                    # Procesador independiente de archivos de proveedores
│   ├── analizador.py               # Parser de archivos de ancho fijo (.txt) y CSV (.csv)
│   ├── errores.py                  # Excepciones y detalle de errores de línea
│   └── protocolo.py                # Protocolo AnalisisArchivos
├── integracion_arca/               # Cliente fiscal SOAP para ARCA (AFIP)
│   ├── cliente_ws.py               # Cliente SOAP WSAA (firma CMS) y WSFEv1 (CAE)
│   ├── servicio.py                 # ServicioEmisionComprobantes y SimuladorServiciosWebARCA
│   └── protocolo.py                # Protocolos EmisionComprobantes y ServiciosWebARCA
├── logica/                         # Capa de Lógica de Negocio pura
│   ├── caja/                       # Apertura, cierre y arqueo de caja
│   ├── catalogo/                   # Catálogo de prendas, precios y desactivación
│   ├── informes/                   # Consultas de reportes por jornada, semana y mes
│   ├── stock/                      # Ajustes manuales y recepción de mercadería
│   ├── usuarios/                   # Usuarios, roles, hash con sal (PBKDF2)
│   └── ventas/                     # Ventas, cambios, anulaciones, impresión y promociones
├── ui/                             # Interfaz gráfica con PySide6 (Qt6)
│   ├── autenticacion.py            # Diálogo de Login y creación del Primer Administrador
│   ├── componentes/                # Componentes reutilizables de formularios de venta
│   ├── contexto.py                 # Contexto de servicios inyectado a las pantallas
│   ├── estilos.py                  # Tema visual y utilidades de estilo Qt6
│   ├── trabajadores.py             # Ejecución asíncrona en segundo plano (QThread/QRunnable)
│   ├── pantalla_abrir_caja.py      # Pantalla de apertura de caja
│   ├── pantalla_ajustar_stock.py   # Pantalla de ajustes manuales de stock
│   ├── pantalla_anular_venta.py    # Pantalla de anulación de comprobantes
│   ├── pantalla_cambio.py          # Pantalla de gestión de cambios de mercadería
│   ├── pantalla_cerrar_caja.py     # Pantalla de cierre y arqueo
│   ├── pantalla_configurar_arca.py # Configuración de datos del negocio, ticketera USB y ARCA
│   ├── pantalla_consulta_catalogo.py # Consulta ágil paginada de productos, talles y precios
│   ├── pantalla_gestionar_productos.py # Alta y edición de productos del catálogo
│   ├── pantalla_gestionar_promociones.py # Planes de cuotas con tarjetas
│   ├── pantalla_gestionar_usuarios.py # Gestión de vendedores y administradores
│   ├── pantalla_importar_coleccion.py # Asistente de importación de colecciones
│   ├── pantalla_informes.py        # Visualización de reportes gerenciales
│   ├── pantalla_recepcion_mercaderia.py # Recepción de pedidos y remitos
│   ├── pantalla_venta.py           # Pantalla principal de ventas (POS)
│   └── ventana_principal.py        # Ventana principal con barra de navegación lateral
├── tests/                          # Suite integral de pruebas con pytest (115 tests)
├── .env.example                    # Plantilla de variables de entorno
├── Dockerfile                      # Imagen Linux con Python 3.12, PySide6, Xvfb y noVNC
├── docker-compose.yml              # Orquestación de PostgreSQL 16, GUI web y suite de tests
├── main.py                         # Punto de entrada CLI y lanzador de la interfaz gráfica
├── pyproject.toml                  # Metadatos del proyecto, dependencias, Ruff, Mypy y Pytest
└── sistema_indumentaria.spec       # Especificación de PyInstaller (--onedir)
```

---

## Instructivo de Instalación y Puesta en Marcha

### Opción A: Instalación en Windows 10 para Usuario Final (Producción)

Esta opción es la recomendada para la PC del local comercial. No requiere tener Python ni herramientas de desarrollo previamente instaladas.

#### 1. Requisitos del Sistema
- PC o notebook con **Windows 10** o superior (64 bits).
- 4 GB de memoria RAM mínimo.
- 1 GB de espacio libre en disco.
- Permisos de Administrador en el equipo.

#### 2. Proceso de Instalación Paso a Paso
1. Descargue (o genere con la **Opción C**) el instalador y ejecútelo con clic derecho -> **Ejecutar como administrador**:
   ```text
   InstaladorSistemaIndumentaria.exe
   ```
2. En el asistente de **Inno Setup**:
   - **Carpeta de destino**: confirme o elija la ruta (por defecto `C:\Program Files\SistemaIndumentaria`).
   - **Tareas adicionales**:
     - Opcional: crear acceso directo en el Escritorio.
     - Marcada por defecto: **Configurar driver USB (WinUSB) para impresora térmica SPRT**.
   - **Configuración de PostgreSQL Local**: ingrese o confirme los parámetros:
     - **Puerto**: `5432` (por defecto).
     - **Nombre de base de datos**: `indumentaria_local` (por defecto).
     - **Clave de superusuario**: `indumentaria_pg_local` por defecto, o ingrese una clave segura de al menos 8 caracteres.
3. **¿Qué realiza el instalador automáticamente?**
   - Instala la aplicación autocontenida con todas sus librerías en `C:\Program Files\SistemaIndumentaria\`.
   - Detecta si existe un servicio de PostgreSQL (`postgresql-x64-16`, `15` o `14`); si no está presente, instala silenciosamente **PostgreSQL 16**.
   - Crea la estructura de directorios en `C:\ProgramData\SistemaIndumentaria\` con subcarpetas `logs\` y `certificados\`.
   - Genera el archivo inicial `C:\ProgramData\SistemaIndumentaria\.env` (si no existía previamente) con `MODO_BD=local`, `URL_BD_LOCAL`, parámetros base del comercio, ARCA en `homologacion` e identificadores USB por defecto de la ticketera SPRT (`0x0483` / `0x5720`).
   - Ejecuta automáticamente el aprovisionamiento de la base de datos y migraciones de Alembic:
     ```cmd
     "C:\Program Files\SistemaIndumentaria\SistemaIndumentaria.exe" --env "C:\ProgramData\SistemaIndumentaria\.env" --inicializar-bd
     ```
   - Si se dejó marcada la tarea de impresora térmica, ejecuta `empaquetado\instalar_driver_impresora.ps1 -Silencioso` para asociar el driver WinUSB (con `wdi-simple.exe` o preparando `zadig.exe`) y registrar sus variables en `.env`.
   - Crea en el Menú Inicio los accesos **Sistema de Gestión - Tienda de Indumentaria**, **Configuracion de SistemaIndumentaria** y **Configurar Impresora Termica USB**.

#### 3. Primer Inicio y Alta del Administrador Raíz
1. Inicie la aplicación desde el acceso directo **Sistema de Gestión - Tienda de Indumentaria**.
2. Al detectar que no existen usuarios registrados, el sistema abrirá automáticamente la pestaña **"Primer Administrador"** en el diálogo de inicio de sesión.
3. Complete los datos iniciales:
   - Nombre completo.
   - Identificador de acceso (usuario).
   - Contraseña.
4. Una vez creado el primer administrador, inicie sesión con estas credenciales.

#### 4. Configuración Posterior (Opcional)
- **Datos del comercio, ticketera USB y certificados ARCA (desde la app):** ingrese con la cuenta Administrador a la pantalla **Configuración del Sistema** para editar los datos impresos en tickets, ajustar el modelo/ancho de la ticketera y cargar los archivos `.crt` y `.key` de ARCA (el sistema los copia a `C:\ProgramData\SistemaIndumentaria\certificados\` y actualiza el `.env` automáticamente).
- **Activar modo nube (Supabase + respaldo local):** edite `C:\ProgramData\SistemaIndumentaria\.env`, cambie `MODO_BD=nube`, complete `URL_BD_NUBE` con su cadena de conexión y reinicie la aplicación (o ejecute `--migrar`) para aplicar el esquema en la nube.
- **Conectar la impresora térmica luego de instalar:** ejecute el acceso directo **Configurar Impresora Termica USB** del Menú Inicio (para más detalle o instalación manual con Zadig, consulte [`docs/guia-empaquetado-instalacion-win10.md`](docs/guia-empaquetado-instalacion-win10.md#6-configuración-de-la-impresora-térmica-usb-en-windows-10)).

#### 5. Verificación de la Instalación
Para verificar que los binarios, el servicio PostgreSQL y las tablas migradas estén en orden, abra una consola de PowerShell en la carpeta del repositorio y ejecute:
```powershell
powershell -ExecutionPolicy Bypass -File ".\empaquetado\verificar_instalacion_win10.ps1"
```

---

### Opción B: Instalación para Desarrolladores (Windows, Linux, macOS)

Para colaborar en el proyecto, correr pruebas o depurar funcionalidades en local:

#### 1. Requisitos Previos
- **Python 3.12 o superior** (`python --version` $\ge$ 3.12).
- **PostgreSQL 16** instalado y en ejecución en `localhost:5432` (también puede levantarlo rápido con Docker mediante `docker compose up -d db`).
- **Git**.

#### 2. Paso a Paso

1. **Clonar el repositorio**:
   ```bash
   git clone <URL_DEL_REPOSITORIO>
   cd proyecto-indumentaria
   ```

2. **Crear y activar el entorno virtual**:
   - En Linux / macOS:
     ```bash
     python3.12 -m venv .venv
     source .venv/bin/activate
     ```
   - En Windows (PowerShell):
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```

3. **Instalar el proyecto y dependencias de desarrollo (`[dev]`)**:
   ```bash
   pip install --upgrade pip
   pip install -e ".[dev]"
   ```
   *(En Linux, si falta alguna librería gráfica de Qt6/X11, instale las dependencias de sistema listadas en el `Dockerfile` o `.github/workflows/ci.yml`.)*

4. **Configurar el archivo de variables de entorno (`.env`)**:
   - En Linux / macOS:
     ```bash
     cp .env.example .env
     ```
   - En Windows (PowerShell):
     ```powershell
     Copy-Item .env.example .env
     ```
   Edite `.env` configurando la URL de su PostgreSQL local (si levantó PostgreSQL con `docker compose up -d db`, el usuario es `postgres` y la clave es `indumentaria_pg_local`):
   ```dotenv
   MODO_BD=local
   URL_BD_LOCAL=postgresql+psycopg://postgres:tu_clave@localhost:5432/indumentaria_local
   NIVEL_LOG=DEBUG
   ```

5. **Crear la base de datos y aplicar las migraciones**:
   El sistema incluye un comando CLI que se conecta a PostgreSQL, crea la base de datos si no existe y aplica todas las versiones de Alembic:
   ```bash
   python main.py --inicializar-bd
   ```

6. **Verificar el estado del entorno**:
   ```bash
   python main.py --verificar-entorno
   ```
   Debe registrar: `Verificacion de entorno exitosa (modo_bd=local, tablas=15).` *(14 tablas del modelo + `alembic_version`).*

7. **Iniciar la aplicación gráfica**:
   ```bash
   python main.py
   ```
   En el primer arranque, cree la cuenta inicial desde la pestaña **Primer Administrador** del diálogo de login.

---

### Opción C: Construcción del Ejecutable e Instalador (Build)

La compilación del ejecutable y del instalador final para Windows se realiza desde una máquina con Windows 10/11:

#### Prerrequisitos de Compilación:
1. **Python 3.12 o superior (64 bits)** configurado en el `PATH`.
2. **Inno Setup 6** instalado (por defecto en `C:\Program Files (x86)\Inno Setup 6\ISCC.exe`).
3. Descargar el instalador oficial de PostgreSQL 16 para Windows x86-64 (EnterpriseDB) y copiarlo en:
   ```text
   empaquetado\redist\postgresql-16-windows-x64.exe
   ```
4. *(Opcional)* Para que el instalador configure el driver WinUSB de la ticketera SPRT sin intervención del usuario, copiar `wdi-simple.exe` o `zadig.exe` en `empaquetado\redist\` (ver `empaquetado/redist/README.md`).

#### Comandos de Construcción (PowerShell):
```powershell
# 1. Compilar únicamente la carpeta con el ejecutable (--onedir en dist\SistemaIndumentaria\)
.\empaquetado\construir_exe.ps1

# 2. Compilar el ejecutable y generar el instalador final (dist\InstaladorSistemaIndumentaria.exe)
.\empaquetado\construir_instalador.ps1
```

---

### Opción D: Despliegue Rápido con Docker y Docker Compose (Multiplataforma)

Permite ejecutar todo el ecosistema (PostgreSQL 16 + la aplicación de escritorio PySide6 accesible desde el navegador web mediante noVNC) en **macOS, Linux o Windows** sin instalar Python ni PostgreSQL en la máquina anfitriona.

#### 1. Iniciar toda la plataforma paso a paso

```bash
docker compose up --build
```

Al levantar los contenedores:
1. El contenedor `db` inicia **PostgreSQL 16**, crea automáticamente la base de datos `indumentaria_local` y las bases de prueba (`indumentaria_test_local` e `indumentaria_test_nube`).
2. El contenedor `app` espera la disponibilidad de la base de datos, ejecuta automáticamente las migraciones de **Alembic** (`python main.py --inicializar-bd`), inicia un servidor X virtual (`Xvfb`), un gestor de ventanas ligero (`fluxbox`) y la pasarela web **noVNC**.
3. **Acceso a la interfaz gráfica**: abra su navegador web e ingrese a:
   ```text
   http://localhost:8080
   ```
   Verá la aplicación de escritorio completa de **Sistema de Gestión de Indumentaria** lista para usar, con soporte para clics, teclado y diálogos modales. *(También puede conectarse por VNC directo en el puerto `5900`.)*

#### 2. Operaciones útiles con Docker

- **Ejecutar en segundo plano (daemon)**:
  ```bash
  docker compose up -d
  ```

- **Ver los registros en tiempo real**:
  ```bash
  docker compose logs -f app
  ```

- **Detener los servicios**:
  ```bash
  docker compose down
  ```

- **Ejecutar la suite completa de pruebas automatizadas dentro de Docker**:
  ```bash
  docker compose run --rm tests
  ```

- **Ejecutar comandos CLI de la aplicación**:
  ```bash
  # Verificar estado de conexión y tablas migradas:
  docker compose run --rm app python main.py --verificar-entorno

  # Aplicar migraciones pendientes:
  docker compose run --rm app python main.py --migrar
  ```

- **Levantar únicamente el servidor PostgreSQL en Docker (para desarrollar con Python local)**:
  ```bash
  docker compose up -d db
  ```
  Esto expone PostgreSQL en `localhost:5432` con usuario `postgres` y clave `indumentaria_pg_local`.

---

## Referencia de Configuración (.env)

El archivo `.env` controla el comportamiento de la base de datos, el módulo fiscal de ARCA, los periféricos y la información legal del comercio:

| Variable | Tipo / Valores | Por Defecto | Descripción |
| :--- | :---: | :---: | :--- |
| `MODO_BD` | `local` \| `nube` | `local` | Define si opera contra la BD local o en modo híbrido con Supabase. |
| `URL_BD_LOCAL` | Cadena de conexión | *(Requerido)* | URL de conexión SQLAlchemy a PostgreSQL local (driver `postgresql+psycopg://`). |
| `URL_BD_NUBE` | Cadena de conexión | *(Opcional)* | URL a PostgreSQL en Supabase. Requerido solo si `MODO_BD=nube`. |
| `NIVEL_LOG` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` | Nivel de detalle del log. |
| `INDUMENTARIA_DATOS_DIR` | Ruta de directorio | Auto | Carpeta de datos y logs. En Windows usa `%ProgramData%\SistemaIndumentaria`. |
| `INDUMENTARIA_RUTA_ENV` | Ruta de archivo | Auto | Permite indicar un archivo `.env` específico de forma explícita. |
| `COMERCIO_NOMBRE` | Texto | `TIENDA DE INDUMENTARIA` | Nombre de fantasía impreso en los tickets. |
| `COMERCIO_RAZON_SOCIAL` | Texto | *(Razón Social)* | Razón social legal del titular del comercio. |
| `COMERCIO_CUIT` | CUIT con guiones | `30-00000000-0` | CUIT del comercio emisor. |
| `COMERCIO_DOMICILIO` | Texto | `Local Comercial` | Dirección física del punto de venta. |
| `COMERCIO_CONDICION_IVA` | Texto | `IVA Responsable Inscripto` | Condición ante el Impuesto al Valor Agregado. |
| `COMERCIO_INGRESOS_BRUTOS` | Texto | *(Vacío)* | N° de inscripción en Ingresos Brutos (o `No Contribuyente`) para Factura B / NC B. |
| `COMERCIO_INICIO_ACTIVIDADES` | Fecha texto | *(Vacío)* | Fecha de inicio de actividades (`DD/MM/AAAA`) exigida por RG 1415 en comprobantes fiscales. |
| `COMERCIO_LEYENDA_PIE` | Texto | *(Leyenda estándar)* | Mensaje impreso al pie de los comprobantes. |
| `ARCA_ENTORNO` | `homologacion` \| `produccion` | `homologacion` | Entorno de ARCA. `produccion` requiere además `ARCA_HABILITAR_PRODUCCION=true`. |
| `ARCA_HABILITAR_PRODUCCION` | `true` \| `false` | `false` | Habilitación explícita requerida para operar en `ARCA_ENTORNO=produccion`. |
| `ARCA_CUIT` | CUIT numérico | Ninguno | CUIT registrado para emitir facturas electrónicas. |
| `ARCA_PUNTO_VENTA` | Entero | `1` | Número de punto de venta habilitado en ARCA para Web Services. |
| `ARCA_RUTA_CERTIFICADO` | Ruta a `.crt` / `.pem` | Ninguno | Certificado digital X.509 emitido por ARCA. |
| `ARCA_RUTA_CLAVE_PRIVADA` | Ruta a `.key` | Ninguno | Clave privada RSA correspondiente al certificado. |
| `ARCA_URL_WSAA` | URL HTTPS | *Según entorno* | Endpoint del Web Service de Autenticación de ARCA. |
| `ARCA_URL_WSFEV1` | URL HTTPS | *Según entorno* | Endpoint del Web Service de Factura Electrónica v1. |
| `ARCA_MONTO_TOPE_SIN_IDENTIFICAR` | Decimal | Ninguno *(sin tope)* | Límite a partir del cual ARCA exige DNI/CUIT del comprador (`10000000.00` según RG 5700/2025). |
| `IMPRESORA_USB_ID_VENDOR` | Hexadecimal / Entero | Ninguno *(en Win: `0x0483`)* | Vendor ID de la impresora térmica USB (ej. `0x0483` SPRT / `0x04b8` Epson). |
| `IMPRESORA_USB_ID_PRODUCT` | Hexadecimal / Entero | Ninguno *(en Win: `0x5720`)* | Product ID de la impresora térmica USB (ej. `0x5720` SPRT / `0x0e15` Epson). |
| `IMPRESORA_USB_IN_EP` | Hexadecimal / Entero | `0x82` *(en Win: `0x81`)* | Endpoint USB de entrada. |
| `IMPRESORA_USB_OUT_EP` | Hexadecimal / Entero | `0x01` | Endpoint USB de salida. |
| `IMPRESORA_ANCHO_COLUMNAS` | Entero ($\ge 24$) | `48` | Cantidad de caracteres por línea (48 para rollos térmicos de 80 mm). |

> [!NOTE]
> Si no se configuran certificados de ARCA, el sistema entra automáticamente en modo `SimuladorServiciosWebARCA`, permitiendo probar la facturación electrónica con respuestas simuladas idénticas a las reales.
> Si no se configura una impresora USB física, se activa el doble en memoria `DobleImpresion`, registrando los tickets en los logs sin interrumpir la operación.

---

## Uso del Sistema y Comandos CLI

El ejecutable `SistemaIndumentaria.exe` (o `python main.py`) dispone de opciones de línea de comandos para tareas de administración y mantenimiento automatizado:

```bash
# Iniciar la interfaz gráfica de usuario:
python main.py

# Crear la base de datos local y correr migraciones de Alembic hasta 'head':
python main.py --inicializar-bd

# Aplicar migraciones pendientes (head) en la base local (y nube si está en modo nube):
python main.py --migrar

# Verificar la conexión a PostgreSQL y la presencia de las tablas:
python main.py --verificar-entorno

# Usar un archivo de configuración específico:
python main.py --env /ruta/personalizada/.env --verificar-entorno
```

---

## Integración Fiscal con ARCA

La comunicación con ARCA se efectúa de manera directa mediante SOAP/XML nativo, sin dependencias externas comerciales (por defecto opera en entorno `homologacion`, bloqueado en la interfaz gráfica):

1. **Autenticación (WSAA)**:
   - Se genera un Ticket de Requerimiento de Acceso (TRA) en XML con sello de tiempo.
   - Se firma criptográficamente mediante CMS (PKCS#7) usando la clave privada y certificado X.509 (`cryptography`).
   - Se envía a `LoginCms` en WSAA y se obtiene un Token y Sign válidos por 12 horas.
   - El sistema almacena en caché el ticket en `certificados/ta_wsfe_<entorno>_<cuit>_cache.xml` y lo renueva automáticamente al expirar.

2. **Facturación Electrónica (WSFEv1)**:
   - Factura B (código comprobante `6`): emitida a consumidor final con IVA discriminado a nivel interno (21%).
   - Nota de Crédito B (código comprobante `8`): emitida en cambios o anulaciones, referenciando formalmente el comprobante de origen.
   - Retorno y almacenamiento de CAE (Código de Autorización Electrónico) y fecha de vencimiento.

3. **Configuración desde la interfaz y prueba manual**:
   - Desde la aplicación, el Administrador puede cargar el CUIT, punto de venta, certificados `.crt`/`.key` y probar la conexión en **Configuración del Sistema**.
   - Para generar claves con OpenSSL, tramitar el certificado en el portal de ARCA (WSASS) y emitir comprobantes de prueba por CLI, consulte [`docs/prueba-manual-arca-homologacion.md`](docs/prueba-manual-arca-homologacion.md).

---

## Hardware y Periféricos

### 1. Lector de Códigos de Barras
- Funciona como emulador de teclado USB (**HID Keyboard Wedge**).
- El sistema cuenta con un interceptor global que normaliza prefijos/sufijos (lectura terminada en `Enter`), filtra lecturas erróneas y enfoca automáticamente los campos de búsqueda en todas las pantallas.

### 2. Impresora Térmica de Tickets
- Soporte para impresoras térmicas estándar de **80 mm** conectadas por USB con comandos **ESC/POS** (mediante `python-escpos`).
- Formato de comprobante optimizado para 48 columnas, con membrete del comercio, detalle de ítems, medios de pago, desglose impositivo y datos fiscales de ARCA (CAE, vencimiento y código de barras).
- En **Windows 10**, requiere asociar el driver **WinUSB** al dispositivo (automatizado en el instalador mediante `empaquetado/instalar_driver_impresora.ps1`, accesible también desde el Menú Inicio *Configurar Impresora Termica USB*, o manualmente con Zadig según [`docs/guia-empaquetado-instalacion-win10.md`](docs/guia-empaquetado-instalacion-win10.md#6-configuración-de-la-impresora-térmica-usb-en-windows-10)).

---

## Ejecución de Pruebas Automatizadas

El proyecto incluye una batería exhaustiva de **115 pruebas automatizadas** con `pytest` (junto a verificaciones de calidad con `ruff` y `mypy`) que validan tanto los escenarios principales de cada caso de uso como sus extensiones, UI y excepciones de negocio:

```bash
# Correr pruebas unitarias rápidas y dobles de prueba (sin requerir base de datos física):
.venv/bin/pytest tests/test_esqueleto.py tests/test_arca.py tests/test_catalogo_importacion.py -k "not postgres"

# Correr la suite completa con base de datos PostgreSQL de prueba:
# (Requiere un servidor PostgreSQL activo o indicar URLs mediante variables)
export URL_BD_LOCAL_PRUEBA="postgresql+psycopg://postgres:clave@localhost:5432/indumentaria_test_local"
export URL_BD_NUBE_PRUEBA="postgresql+psycopg://postgres:clave@localhost:5432/indumentaria_test_nube"
.venv/bin/pytest

# Verificación estática (linter y chequeo de tipos):
.venv/bin/ruff check .
.venv/bin/mypy acceso_datos configuracion importacion integracion_arca logica ui main.py
```

---

## Documentación Complementaria

Para profundizar en las especificaciones de diseño, consulte los documentos ubicados en `docs/`:

- [`casos-de-uso.md`](docs/casos-de-uso.md): Especificaciones formales Fully Dressed de cada caso de uso (actores, precondiciones, garantías mínimas y de éxito, flujos principales y extensiones).
- [`modelado-uml.md`](docs/modelado-uml.md): Diagramas de componentes, puertos, interfaces y diagrama de despliegue físico bajo estándar UML 2.5.1.
- [`guia-empaquetado-instalacion-win10.md`](docs/guia-empaquetado-instalacion-win10.md): Instrucciones operativas paso a paso para la generación del `.exe` e instalador para Windows 10.
- [`prueba-manual-arca-homologacion.md`](docs/prueba-manual-arca-homologacion.md): Manual para homologar credenciales y certificados con los Web Services de ARCA.
