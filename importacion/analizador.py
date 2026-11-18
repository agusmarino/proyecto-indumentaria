"""Analizador de archivos de colecciones de proveedores (ancho fijo aart-*.txt y CSV)."""

import csv
from decimal import Decimal, InvalidOperation
import io
import logging
from pathlib import Path
import re

from importacion.errores import ErrorFormatoArchivoInvalido
from importacion.modelos import (
    ErrorFilaImportacion,
    RegistroProductoImportado,
    ResultadoAnalisisArchivo,
)

logger = logging.getLogger("indumentaria.importacion.analizador")

_COLUMNAS_CSV_REQUERIDAS = {
    "codigo",
    "nombre",
    "categoria",
    "talle",
    "precio_compra",
    "precio_venta",
}

_SINONIMOS_COLUMNAS: dict[str, tuple[str, ...]] = {
    "codigo": (
        "codigo",
        "código",
        "cod",
        "articulo",
        "artículo",
        "art",
        "item",
        "codigo_producto",
    ),
    "nombre": (
        "nombre",
        "descripcion",
        "descripción",
        "desc",
        "producto",
        "detalle",
        "nombre_producto",
    ),
    "categoria": (
        "categoria",
        "categoría",
        "rubro",
        "familia",
        "seccion",
        "sección",
    ),
    "talle": (
        "talle",
        "talla",
        "size",
        "tamano",
        "tamaño",
    ),
    "precio_compra": (
        "precio_compra",
        "precio compra",
        "preciocompra",
        "compra",
        "costo",
        "precio_costo",
        "precio costo",
        "p_compra",
        "pc",
    ),
    "precio_venta": (
        "precio_venta",
        "precio venta",
        "precioventa",
        "venta",
        "precio",
        "pvp",
        "precio_lista",
        "precio lista",
        "p_venta",
        "pv",
    ),
}

_LARGO_MINIMO_ANCHO_FIJO = 102
_CUANTIZACION_PRECIO = Decimal("0.01")


def _leer_texto_archivo(ruta: Path) -> str:
    """Lee el contenido de un archivo probando UTF-8 (con o sin BOM) y Latin-1 como respaldo."""
    if not ruta.exists() or not ruta.is_file():
        raise ErrorFormatoArchivoInvalido(f"El archivo '{ruta}' no existe.")

    datos_crudos = ruta.read_bytes()
    if not datos_crudos.strip():
        raise ErrorFormatoArchivoInvalido(f"El archivo '{ruta.name}' esta vacio.")

    try:
        return datos_crudos.decode("utf-8-sig")
    except UnicodeDecodeError:
        return datos_crudos.decode("latin-1")


def _parece_linea_ancho_fijo(linea: str) -> bool:
    """Determina si una linea responde a la estructura general de ancho fijo (170 caracteres)."""
    if len(linea) < _LARGO_MINIMO_ANCHO_FIJO:
        return False

    try:
        Decimal(linea[53:65].strip())
        Decimal(linea[65:77].strip())
    except (InvalidOperation, ValueError):
        return False

    return True


def _separar_codigo_y_variante(codigo_completo: str) -> tuple[str, str] | None:
    """Separa ``codigo_completo`` en ``(codigo_base, variante)`` usando '%', '$', '-' o '/'."""
    for separador in ("%", "$", "-", "/"):
        if separador in codigo_completo:
            partes = codigo_completo.split(separador, maxsplit=1)
            base = partes[0].strip()
            variante = partes[1].strip()
            if base and variante:
                return base, variante
            if base and not variante:
                return None
    limpio = codigo_completo.strip()
    if limpio:
        return limpio, ""
    return None


class AnalizadorArchivosColeccion:
    """Implementacion del componente Importacion de archivos que provee ``AnalisisArchivos``."""

    def analizar_archivo(
        self,
        ruta_archivo: Path | str,
        *,
        categoria_por_defecto: str | None = None,
    ) -> ResultadoAnalisisArchivo:
        """Lee y analiza un archivo de coleccion (ancho fijo ``aart-*.txt`` o CSV)."""
        ruta = Path(ruta_archivo)
        contenido = _leer_texto_archivo(ruta)

        # Los archivos de ancho fijo pueden separar registros con \r\n, \n o salto de pagina \x0c
        lineas_no_vacias = [
            linea
            for linea in re.split(r"\r\n|\r|\n|\x0c", contenido)
            if linea.strip()
        ]
        if not lineas_no_vacias:
            raise ErrorFormatoArchivoInvalido(
                f"El archivo '{ruta.name}' no contiene registros."
            )

        # 1. Detectar si el archivo contiene lineas de ancho fijo (170 caracteres con importes en posiciones fijas)
        if any(_parece_linea_ancho_fijo(linea) for linea in lineas_no_vacias[:10]):
            return self._analizar_ancho_fijo(
                lineas_no_vacias,
                nombre_archivo=ruta.name,
                categoria_por_defecto=categoria_por_defecto,
            )

        # 2. Si no es ancho fijo, analizar como archivo delimitado (CSV / TSV / texto con separadores)
        return self._analizar_csv(
            contenido,
            nombre_archivo=ruta.name,
            categoria_por_defecto=categoria_por_defecto,
        )

    def _analizar_ancho_fijo(
        self,
        lineas: list[str],
        *,
        nombre_archivo: str,
        categoria_por_defecto: str | None,
    ) -> ResultadoAnalisisArchivo:
        """Analiza registros de ancho fijo (170 caracteres, posiciones fijas)."""
        registros: list[RegistroProductoImportado] = []
        errores: list[ErrorFilaImportacion] = []
        cat_fija = (
            categoria_por_defecto.strip()
            if categoria_por_defecto and categoria_por_defecto.strip()
            else None
        )

        for numero_fila, linea in enumerate(lineas, start=1):
            codigo_crudo = linea[0:19].strip() if len(linea) >= 19 else linea.strip()

            if len(linea) < _LARGO_MINIMO_ANCHO_FIJO:
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo_crudo,
                        motivo=(
                            f"Longitud de linea invalida ({len(linea)} caracteres; "
                            f"minimo requerido {_LARGO_MINIMO_ANCHO_FIJO})."
                        ),
                    )
                )
                continue

            desglose = _separar_codigo_y_variante(codigo_crudo)
            if desglose is None:
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo_crudo,
                        motivo=(
                            "El codigo debe incluir codigo base y variante separados por '%' o '$'."
                        ),
                    )
                )
                continue

            codigo_base, variante = desglose
            nombre = linea[19:49].strip()
            if not nombre:
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo_crudo,
                        motivo="La descripcion (nombre del producto) esta vacia.",
                    )
                )
                continue

            texto_precio_venta = linea[53:65].strip()
            texto_precio_compra = linea[65:77].strip()
            try:
                precio_venta = Decimal(texto_precio_venta).quantize(_CUANTIZACION_PRECIO)
                precio_compra = Decimal(texto_precio_compra).quantize(
                    _CUANTIZACION_PRECIO
                )
            except (InvalidOperation, ValueError):
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo_crudo,
                        motivo="Los importes de precio de venta o compra no son numericos.",
                    )
                )
                continue

            if precio_venta < Decimal("0.00") or precio_compra < Decimal("0.00"):
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo_crudo,
                        motivo="Los precios de compra y venta no pueden ser negativos.",
                    )
                )
                continue

            talle = (
                variante[-2:]
                if len(variante) >= 2
                else (variante if variante else "U")
            )
            categoria = cat_fija if cat_fija is not None else nombre.split()[0]

            registros.append(
                RegistroProductoImportado(
                    numero_fila=numero_fila,
                    codigo=codigo_crudo,
                    nombre=nombre,
                    categoria=categoria,
                    talle=talle,
                    precio_compra=precio_compra,
                    precio_venta=precio_venta,
                    codigo_base=codigo_base,
                    variante=variante,
                )
            )

        logger.info(
            "Archivo de ancho fijo '%s' analizado: %d registro(s) valido(s), %d con error.",
            nombre_archivo,
            len(registros),
            len(errores),
        )
        return ResultadoAnalisisArchivo(
            registros=tuple(registros),
            errores=tuple(errores),
        )

    def _analizar_csv(
        self,
        contenido: str,
        *,
        nombre_archivo: str,
        categoria_por_defecto: str | None,
    ) -> ResultadoAnalisisArchivo:
        """Analiza un archivo CSV con encabezados."""
        lineas = [linea for linea in contenido.splitlines() if linea.strip()]
        if not lineas:
            raise ErrorFormatoArchivoInvalido(
                f"El archivo CSV '{nombre_archivo}' esta vacio."
            )

        encabezado_crudo = lineas[0]
        conteos = {
            ";": encabezado_crudo.count(";"),
            "\t": encabezado_crudo.count("\t"),
            ",": encabezado_crudo.count(","),
            "|": encabezado_crudo.count("|"),
        }
        delimitador = max(conteos, key=lambda sep: conteos[sep])
        if conteos[delimitador] == 0:
            delimitador = ","

        lector = csv.DictReader(io.StringIO("\n".join(lineas)), delimiter=delimitador)
        if not lector.fieldnames:
            raise ErrorFormatoArchivoInvalido(
                f"El archivo CSV '{nombre_archivo}' no posee encabezados."
            )

        nombres_en_archivo = {
            nombre_col.strip().lower(): nombre_col
            for nombre_col in lector.fieldnames
            if nombre_col is not None
        }

        # Resolver cada columna estandar usando su nombre exacto o sinonimos
        mapa_columnas: dict[str, str] = {}
        for campo_estandar, sinonimos in _SINONIMOS_COLUMNAS.items():
            for sin in sinonimos:
                if sin in nombres_en_archivo:
                    mapa_columnas[campo_estandar] = nombres_en_archivo[sin]
                    break

        cat_fija = (
            categoria_por_defecto.strip()
            if categoria_por_defecto and categoria_por_defecto.strip()
            else None
        )

        faltantes = set()
        for col_req in ("codigo", "nombre", "talle", "precio_compra", "precio_venta"):
            if col_req not in mapa_columnas:
                faltantes.add(col_req)
        if "categoria" not in mapa_columnas and not cat_fija:
            faltantes.add("categoria")

        if faltantes:
            columnas_ordenadas = ", ".join(sorted(faltantes))
            raise ErrorFormatoArchivoInvalido(
                f"El archivo CSV '{nombre_archivo}' no contiene las columnas requeridas: {columnas_ordenadas}."
            )

        registros: list[RegistroProductoImportado] = []
        errores: list[ErrorFilaImportacion] = []
        cat_fija = (
            categoria_por_defecto.strip()
            if categoria_por_defecto and categoria_por_defecto.strip()
            else None
        )

        filas = list(lector)
        if not filas:
            raise ErrorFormatoArchivoInvalido(
                f"El archivo CSV '{nombre_archivo}' no contiene filas de productos."
            )

        for numero_fila, fila in enumerate(filas, start=2):
            codigo = (fila.get(mapa_columnas["codigo"]) or "").strip()
            nombre = (fila.get(mapa_columnas["nombre"]) or "").strip()
            categoria_fila = (
                (fila.get(mapa_columnas["categoria"]) or "").strip()
                if "categoria" in mapa_columnas
                else ""
            )
            talle = (fila.get(mapa_columnas["talle"]) or "").strip()
            precio_compra_txt = (fila.get(mapa_columnas["precio_compra"]) or "").strip()
            precio_venta_txt = (fila.get(mapa_columnas["precio_venta"]) or "").strip()

            categoria = categoria_fila or (cat_fija or "")
            if not codigo or not nombre or not categoria or not talle:
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo,
                        motivo="Faltan datos obligatorios (codigo, nombre, categoria o talle).",
                    )
                )
                continue

            try:
                precio_compra = Decimal(precio_compra_txt).quantize(_CUANTIZACION_PRECIO)
                precio_venta = Decimal(precio_venta_txt).quantize(_CUANTIZACION_PRECIO)
            except (InvalidOperation, ValueError):
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo,
                        motivo="Los importes de precio_compra o precio_venta no son numericos.",
                    )
                )
                continue

            if precio_compra < Decimal("0.00") or precio_venta < Decimal("0.00"):
                errores.append(
                    ErrorFilaImportacion(
                        numero_fila=numero_fila,
                        codigo_crudo=codigo,
                        motivo="Los precios de compra y venta no pueden ser negativos.",
                    )
                )
                continue

            desglose = _separar_codigo_y_variante(codigo)
            codigo_base = desglose[0] if desglose else None
            variante = desglose[1] if desglose else None

            registros.append(
                RegistroProductoImportado(
                    numero_fila=numero_fila,
                    codigo=codigo,
                    nombre=nombre,
                    categoria=categoria,
                    talle=talle,
                    precio_compra=precio_compra,
                    precio_venta=precio_venta,
                    codigo_base=codigo_base,
                    variante=variante,
                )
            )

        logger.info(
            "Archivo CSV '%s' analizado: %d registro(s) valido(s), %d con error.",
            nombre_archivo,
            len(registros),
            len(errores),
        )
        return ResultadoAnalisisArchivo(
            registros=tuple(registros),
            errores=tuple(errores),
        )
