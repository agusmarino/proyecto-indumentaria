# Prueba Manual en el Entorno de Homologación de ARCA (Etapa 08)

Esta guía documenta paso a paso cómo ejecutar y verificar una prueba real contra los servicios web de homologación de **ARCA** (`WSAA` y `WSFEv1`) para emitir una **Factura B** (código `6`) y una **Nota de Crédito B** (código `8`) sin incluir certificados ni claves en el repositorio.

---

## 1. Requisitos previos y generación de certificados (fuera del repositorio)

1. Crear una carpeta local excluida por `.gitignore` (por ejemplo, `certificados/` en la raíz del proyecto, que ya figura en `.gitignore`).
2. Generar la clave privada RSA de 2048 bits y la solicitud de certificado (CSR) con tu CUIT y nombre de computador fiscal:
   ```bash
   mkdir -p certificados
   openssl genrsa -out certificados/homologacion.key 2048
   openssl req -new -key certificados/homologacion.key \
     -subj "/C=AR/O=Tienda Indumentaria/CN=tienda-homologacion/serialNumber=CUIT 20XXXXXXXXX" \
     -out certificados/homologacion.csr
   ```
3. Ingresar con Clave Fiscal al portal de ARCA -> servicio **WSASS - Autogestión Certificados Homologación**:
   - Crear un nuevo certificado pegando el contenido de `certificados/homologacion.csr` y guardar el archivo PEM devuelto en `certificados/homologacion.crt`.
   - En WSASS -> **Crear autorización a servicio**, asociar el computador fiscal al servicio **`wsfe` (Facturación Electrónica)**.

---

## 2. Variables de entorno locales (`.env`)

Configurar en el archivo `.env` local (nunca versionado en Git):

```dotenv
ARCA_ENTORNO=homologacion
ARCA_CUIT=20XXXXXXXXX
ARCA_PUNTO_VENTA=1
ARCA_RUTA_CERTIFICADO=certificados/homologacion.crt
ARCA_RUTA_CLAVE_PRIVADA=certificados/homologacion.key
ARCA_URL_WSAA=https://wsaahomo.afip.gov.ar/ws/services/LoginCms
ARCA_URL_WSFEV1=https://wswhomo.afip.gov.ar/wsfev1/service.asmx
ARCA_MONTO_TOPE_SIN_IDENTIFICAR=10000000.00
```

---

## 3. Ejecución de la prueba manual contra ARCA Homologación

Con el entorno virtual activado y las variables de `.env` configuradas, ejecutar el siguiente comando desde la raíz del proyecto:

```bash
.venv/bin/python -c '
from decimal import Decimal
from pathlib import Path
from configuracion import cargar_configuracion, configurar_registro
from integracion_arca import (
    ClienteServiciosWebARCA,
    ComprobanteAsociadoARCA,
    ServicioEmisionComprobantes,
    TipoComprobanteFiscal,
)

configurar_registro(nivel="INFO")
cfg = cargar_configuracion()

assert cfg.arca_cuit and cfg.arca_punto_venta, "Configurar ARCA_CUIT y ARCA_PUNTO_VENTA en .env"
assert cfg.arca_ruta_certificado and cfg.arca_ruta_clave_privada, "Configurar rutas .crt y .key en .env"

cliente_ws = ClienteServiciosWebARCA(
    cuit=cfg.arca_cuit,
    ruta_certificado=cfg.arca_ruta_certificado,
    ruta_clave_privada=cfg.arca_ruta_clave_privada,
    entorno=cfg.arca_entorno,
    url_wsaa=cfg.arca_url_wsaa,
    url_wsfev1=cfg.arca_url_wsfev1,
    ruta_cache_ta=Path("credenciales/ta_wsfe_homo.json"),
)

servicio = ServicioEmisionComprobantes(
    servicios_web=cliente_ws,
    punto_venta_defecto=cfg.arca_punto_venta,
    monto_tope_sin_identificar=cfg.arca_monto_tope_sin_identificar,
)

# 1. Emitir Factura B de prueba por $12.100,00 (Neto $10.000,00 + IVA 21% $2.100,00)
factura = servicio.emitir_factura_b(importe_total=Decimal("12100.00"))
print("FACTURA B AUTORIZADA:", factura)

# 2. Emitir Nota de Crédito B vinculada a la Factura B recién emitida
asociado = ComprobanteAsociadoARCA(
    punto_venta=factura.punto_venta,
    numero_comprobante=factura.numero_comprobante,
    tipo_comprobante=TipoComprobanteFiscal.FACTURA_B,
    fecha_comprobante=factura.emitido_en.date(),
)
nota_credito = servicio.emitir_nota_credito_b(
    importe_total=Decimal("12100.00"),
    comprobante_asociado=asociado,
)
print("NOTA DE CREDITO B AUTORIZADA:", nota_credito)
'
```

---

## 4. Resultado esperado y criterios de verificación

1. **Autenticación WSAA (`LoginCms`)**:
   - Se genera el `loginTicketRequest` en horario `America/Argentina/Buenos_Aires`, se firma en formato CMS/PKCS#7 con `cryptography` y WSAA devuelve un `token` y `sign` válidos por 12 horas.
   - El Ticket de Acceso queda guardado en `credenciales/ta_wsfe_homo.json` (ignorado por Git) para reutilizarse en ejecuciones siguientes sin provocar el error `coe.alreadyAuthenticated`.
2. **Emisión de Factura B (`CbteTipo = 6`)**:
   - Consulta `FECompUltimoAutorizado` para el punto de venta configurado y solicita el próximo número correlativo (`ultimo + 1`).
   - `FECAESolicitar` devuelve `Resultado = 'A'`, un `CAE` numérico de 14 dígitos y su fecha de vencimiento (`CAEFchVto`).
3. **Emisión de Nota de Crédito B (`CbteTipo = 8`)**:
   - Incluye el bloque `<CbtesAsoc>` referenciando el punto de venta, número y fecha de la Factura B original.
   - `FECAESolicitar` devuelve `Resultado = 'A'`, su propio `CAE` de 14 dígitos y su número correlativo de Nota de Crédito B.
