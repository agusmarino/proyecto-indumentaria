# Reglas del proyecto: sistema de gestión para tienda de indumentaria

Guardar como `.agent/rules/proyecto.md` en la raíz del repositorio.

## Contexto

Aplicación de escritorio para una tienda minorista de indumentaria en Argentina.
La documentación de referencia está en `docs/`:

- `docs/casos-de-uso.md`: casos de uso en formato Fully Dressed (Cockburn).
- `docs/modelado-uml.md`: componentes, interfaces, despliegue y decisiones de modelado.

Si algo contradice esos documentos, mandan los documentos. Si algo no está definido,
preguntá en lugar de inventar.

## Stack

- Python `3.12` (`>=3.12,<3.13`), fijado en `pyproject.toml`.
- Interfaz de usuario con **PySide6**. No usar PyQt6 (licencia GPL). Revisar la licencia de cada módulo de Qt que se use.
- Base de datos **PostgreSQL**: una instalación local y, en modo nube, Supabase usado **solo como base de datos**. No usar Auth, Storage, Edge Functions ni Realtime de Supabase.
- Driver y migraciones: `psycopg` (v3) + `SQLAlchemy` (>=2.0) + `Alembic`.
- Configuración: archivo `.env` (con `python-dotenv`) y variables de entorno.
- Pruebas con pytest.
- Destino: Windows 10. Se empaqueta como un `.exe` que incluye Python; el instalador instala PostgreSQL.

## Arquitectura

Una carpeta por componente directamente en la raíz del repositorio (`ui`, `logica`, `integracion_arca`, `importacion`, `acceso_datos`, más `configuracion`). Los componentes y sus responsabilidades están en `docs/modelado-uml.md`.

- `ui`: pantallas PySide6. Solo presentación y captura de acciones.
- `logica`: partes `catalogo`, `stock`, `ventas`, `caja`, `informes` y `usuarios`. Reglas de negocio y permisos.
- `integracion_arca`: emisión de facturas y notas de crédito ante ARCA.
- `importacion`: lectura y análisis de los archivos de catálogos de las marcas.
- `acceso_datos`: lectura y escritura en las bases de datos.

Cada parte de la lógica expone una interfaz propia mediante `typing.Protocol` (`@runtime_checkable`):
GestionCatalogo, GestionStock, GestionVentas, GestionCaja, ConsultaInformes, GestionUsuarios.
Otras interfaces (`typing.Protocol`): EmisionComprobantes, ServiciosWebARCA, AnalisisArchivos, Persistencia, BaseDeDatosLocal, BaseDeDatosNube e Impresion.

**Dependencias permitidas**

- `ui` usa solo las interfaces de la lógica.
- `ventas` usa stock, caja, catalogo, integracion_arca e Impresion.
- `catalogo` usa stock e importacion.
- Todas las partes de la lógica usan Persistencia.

**Prohibido**

- Que `ui` acceda directo a `acceso_datos` o a `importacion`.
- Que `importacion` escriba en la base: devuelve registros y `catalogo` aplica las reglas y guarda.
- Dependencias circulares entre componentes.
- Lógica de negocio dentro de las pantallas.

## Reglas de negocio que no se negocian

- El código identifica de forma única un producto y un talle. El stock se lleva por código.
- No se puede vender un producto con stock 0.
- Los productos y los usuarios no se borran: se desactivan. Desactivar un producto pone su stock en cero.
- Comprobantes: factura B a consumidor final (el comercio es responsable inscripto) o ticket no fiscal.
- Si ARCA falla al facturar una venta, se ofrece reintentar o emitir ticket no fiscal. Si falla una nota de crédito, solo se reintenta.
- Cambios: el saldo a favor es el precio actual de la prenda devuelta y se usa en el acto. No se cambia por una prenda más barata y no hay devolución de efectivo. La nota de crédito va solo por la prenda devuelta y por el valor de la venta original.
- Anular una venta: solo el Administrador, con caja abierta; se refleja como importe negativo en la jornada actual y no se devuelve efectivo.
- Permisos: el Vendedor consulta sin editar y opera caja, ventas y cambios. El Administrador hace todo lo anterior y además gestiona catálogo, stock, usuarios, promociones, anulaciones e informes. Se verifican en la lógica y también en la interfaz.
- Base de datos: en modo local se lee y escribe en la local. En modo nube se lee de Supabase y se escribe en Supabase y en la local.

## Convenciones de código

- Tipado estático y docstrings en español.
- Dinero siempre con `Decimal`, nunca con `float`.
- Fechas y horas en la zona horaria de Buenos Aires.
- Idioma de los nombres de código: español sin tildes en todo el código (`Venta`, `Caja`, `Catalogo`, `GestionCatalogo`, `ModoBaseDatos`).
- Registrar eventos importantes con `logging`.
- Cada caso de uso lleva pruebas del escenario principal y de sus extensiones, con una base de datos de prueba aislada.

## Seguridad

- No guardar en el código ni en el repositorio claves, contraseñas, certificados ni credenciales de ARCA o de Supabase.
- Esos datos se leen de configuración o variables de entorno, y sus archivos van en `.gitignore`.
- En desarrollo se usa el entorno de homologación de ARCA. No emitir comprobantes reales.

## Forma de trabajar

- Usar Planning Mode: primero el plan de implementación, y recién después el código.
- Una tarea por componente o caso de uso, sin tocar archivos fuera del alcance pedido.
- Si un cambio modifica el diseño, actualizar `docs/modelado-uml.md`.

## Decisiones abiertas: preguntar antes de decidir

- Qué pasa si una de las dos escrituras falla en modo nube.
- Modelo de la impresora térmica y librería de impresión.
- Formato de los archivos de colecciones de las marcas.
- Plazo máximo para cambios y cómo evitar un segundo cambio de la misma prenda.
