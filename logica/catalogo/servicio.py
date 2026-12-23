"""Implementacion del servicio de Catalogo (CU 6.5, 6.6 y 6.7)."""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal, InvalidOperation
import logging
import math
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from acceso_datos import Persistencia, Producto, Stock
from configuracion import ZONA_HORARIA
from importacion import AnalisisArchivos, ErrorFilaImportacion
from logica.catalogo.errores import (
    ErrorCodigoProductoDuplicado,
    ErrorDatosProductoInvalidos,
    ErrorProductoNoEncontrado,
)
from logica.catalogo.modelos import (
    DatosProductoCatalogo,
    PaginaProductosCatalogo,
    ResumenImportacion,
)
from logica.stock import GestionStock
from logica.usuarios import GestionUsuarios, Permiso, RolUsuario

logger = logging.getLogger("indumentaria.logica.catalogo")

_CUANTIZACION_PRECIO = Decimal("0.01")


def _ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def _normalizar_texto(valor: str, nombre_campo: str, largo_maximo: int) -> str:
    """Valida que un campo de texto sea una cadena no vacia dentro del largo permitido."""
    if not isinstance(valor, str):
        raise ErrorDatosProductoInvalidos(
            f"El campo '{nombre_campo}' debe ser una cadena de texto."
        )
    limpio = valor.strip()
    if not limpio:
        raise ErrorDatosProductoInvalidos(
            f"El campo '{nombre_campo}' es obligatorio y no puede estar vacio."
        )
    if len(limpio) > largo_maximo:
        raise ErrorDatosProductoInvalidos(
            f"El campo '{nombre_campo}' no puede superar los {largo_maximo} caracteres."
        )
    return limpio


def _normalizar_precio(valor: Decimal, nombre_campo: str) -> Decimal:
    """Valida que un precio sea un Decimal no negativo (prohibiendo float)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorDatosProductoInvalidos(
            f"El campo '{nombre_campo}' debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorDatosProductoInvalidos(
            f"El campo '{nombre_campo}' no contiene un importe Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_PRECIO)
    except InvalidOperation as exc:
        raise ErrorDatosProductoInvalidos(
            f"El campo '{nombre_campo}' excede la precision permitida."
        ) from exc

    if cuantizado < Decimal("0.00"):
        raise ErrorDatosProductoInvalidos(
            f"El campo '{nombre_campo}' no puede ser negativo."
        )
    return cuantizado


def _a_datos_producto(
    producto: Producto,
    *,
    incluir_precio_compra: bool,
) -> DatosProductoCatalogo:
    """Convierte una entidad ``Producto`` y su ``Stock`` asociado en ``DatosProductoCatalogo``."""
    cantidad_stock = producto.stock.cantidad if producto.stock is not None else 0
    return DatosProductoCatalogo(
        codigo=producto.codigo,
        nombre=producto.nombre,
        categoria=producto.categoria,
        talle=producto.talle,
        precio_compra=producto.precio_compra if incluir_precio_compra else None,
        precio_venta=producto.precio_venta,
        stock=cantidad_stock,
        activo=producto.activo,
        actualizado_en=producto.actualizado_en,
    )


class ServicioCatalogo:
    """Implementacion de la interfaz ``GestionCatalogo``."""

    def __init__(
        self,
        persistencia: Persistencia,
        gestion_usuarios: GestionUsuarios,
        gestion_stock: GestionStock,
        analizador_archivos: AnalisisArchivos,
    ) -> None:
        self._persistencia = persistencia
        self._gestion_usuarios = gestion_usuarios
        self._gestion_stock = gestion_stock
        self._analizador_archivos = analizador_archivos

    @staticmethod
    def _aplicar_filtros_consulta(
        consulta: Any,
        *,
        criterio_limpio: str,
        mostrar_inactivos: bool,
    ) -> Any:
        if not mostrar_inactivos:
            consulta = consulta.where(Producto.activo.is_(True))

        if criterio_limpio:
            patron = f"%{criterio_limpio}%"
            consulta = consulta.where(
                or_(
                    Producto.codigo.ilike(patron),
                    Producto.nombre.ilike(patron),
                    Producto.categoria.ilike(patron),
                )
            )
        return consulta

    def consultar_productos(
        self,
        criterio: str = "",
        *,
        actor_id: UUID,
        incluir_desactivados: bool = False,
    ) -> list[DatosProductoCatalogo]:
        """Consulta productos por codigo, nombre o categoria (CU 6.5)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.CONSULTAR_CATALOGO
        )
        es_admin = actor.rol == RolUsuario.ADMINISTRADOR
        mostrar_inactivos = es_admin and incluir_desactivados
        criterio_limpio = criterio.strip() if isinstance(criterio, str) else ""

        with self._persistencia.sesion_lectura() as sesion:
            consulta = self._aplicar_filtros_consulta(
                select(Producto).options(joinedload(Producto.stock)),
                criterio_limpio=criterio_limpio,
                mostrar_inactivos=mostrar_inactivos,
            )
            consulta = consulta.order_by(Producto.codigo.asc())
            entidades = list(sesion.scalars(consulta).all())
            return [
                _a_datos_producto(p, incluir_precio_compra=es_admin)
                for p in entidades
            ]

    def consultar_productos_paginado(
        self,
        criterio: str = "",
        *,
        actor_id: UUID,
        incluir_desactivados: bool = False,
        pagina: int = 1,
        tamano_pagina: int = 20,
    ) -> PaginaProductosCatalogo:
        """Consulta una pagina de productos directamente en SQL con COUNT y LIMIT/OFFSET."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.CONSULTAR_CATALOGO
        )
        es_admin = actor.rol == RolUsuario.ADMINISTRADOR
        mostrar_inactivos = es_admin and incluir_desactivados
        criterio_limpio = criterio.strip() if isinstance(criterio, str) else ""
        tamano_valido = max(1, min(int(tamano_pagina), 500))
        pagina_solicitada = max(1, int(pagina))

        with self._persistencia.sesion_lectura() as sesion:
            consulta_total = self._aplicar_filtros_consulta(
                select(func.count(Producto.codigo)),
                criterio_limpio=criterio_limpio,
                mostrar_inactivos=mostrar_inactivos,
            )
            total = int(sesion.scalar(consulta_total) or 0)
            if total == 0:
                return PaginaProductosCatalogo(
                    items=(),
                    total=0,
                    pagina=1,
                    tamano_pagina=tamano_valido,
                )

            total_paginas = max(1, math.ceil(total / tamano_valido))
            pagina_efectiva = min(pagina_solicitada, total_paginas)
            offset = (pagina_efectiva - 1) * tamano_valido

            consulta_pagina = self._aplicar_filtros_consulta(
                select(Producto).options(joinedload(Producto.stock)),
                criterio_limpio=criterio_limpio,
                mostrar_inactivos=mostrar_inactivos,
            )
            consulta_pagina = (
                consulta_pagina.order_by(Producto.codigo.asc())
                .limit(tamano_valido)
                .offset(offset)
            )
            entidades = list(sesion.scalars(consulta_pagina).all())
            items = tuple(
                _a_datos_producto(p, incluir_precio_compra=es_admin)
                for p in entidades
            )
            return PaginaProductosCatalogo(
                items=items,
                total=total,
                pagina=pagina_efectiva,
                tamano_pagina=tamano_valido,
            )

    def obtener_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Obtiene el detalle de un producto por su codigo exacto (CU 6.5)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.CONSULTAR_CATALOGO
        )
        es_admin = actor.rol == RolUsuario.ADMINISTRADOR
        codigo_limpio = _normalizar_texto(codigo, "codigo", 64)

        with self._persistencia.sesion_lectura() as sesion:
            consulta = (
                select(Producto)
                .options(joinedload(Producto.stock))
                .where(Producto.codigo == codigo_limpio)
            )
            producto = sesion.scalar(consulta)
            if producto is None or (not es_admin and not producto.activo):
                raise ErrorProductoNoEncontrado(
                    f"El producto con codigo '{codigo_limpio}' no existe o no esta disponible."
                )
            return _a_datos_producto(producto, incluir_precio_compra=es_admin)

    def crear_producto(
        self,
        codigo: str,
        nombre: str,
        categoria: str,
        talle: str,
        precio_compra: Decimal,
        precio_venta: Decimal,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Da de alta manualmente un producto con stock inicial cero (CU 6.7 Variante A)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.GESTIONAR_PRODUCTOS)

        codigo_limpio = _normalizar_texto(codigo, "codigo", 64)
        nombre_limpio = _normalizar_texto(nombre, "nombre", 200)
        categoria_limpia = _normalizar_texto(categoria, "categoria", 100)
        talle_limpio = _normalizar_texto(talle, "talle", 30)
        compra_valida = _normalizar_precio(precio_compra, "precio_compra")
        venta_valida = _normalizar_precio(precio_venta, "precio_venta")

        def _operacion_alta(sesion: Session) -> DatosProductoCatalogo:
            existente = sesion.get(Producto, codigo_limpio)
            if existente is not None:
                logger.warning(
                    "Rechazo de alta de producto (Extension A2a): codigo '%s' ya existe.",
                    codigo_limpio,
                )
                raise ErrorCodigoProductoDuplicado(
                    f"El producto con codigo '{codigo_limpio}' ya existe en el catalogo."
                )

            ahora = _ahora_buenos_aires()
            nuevo_producto = Producto(
                codigo=codigo_limpio,
                nombre=nombre_limpio,
                categoria=categoria_limpia,
                talle=talle_limpio,
                precio_compra=compra_valida,
                precio_venta=venta_valida,
                activo=True,
                actualizado_en=ahora,
            )
            nuevo_stock = Stock(
                codigo_producto=codigo_limpio,
                cantidad=0,
                actualizado_en=ahora,
            )
            nuevo_producto.stock = nuevo_stock
            sesion.add_all([nuevo_producto, nuevo_stock])
            sesion.flush()
            return _a_datos_producto(nuevo_producto, incluir_precio_compra=True)

        creado = self._persistencia.ejecutar_escritura(_operacion_alta)
        logger.info(
            "Producto '%s' (%s) dado de alta por actor_id=%s.",
            creado.codigo,
            creado.nombre,
            actor_id,
        )
        return creado

    def modificar_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
        nombre: str | None = None,
        categoria: str | None = None,
        talle: str | None = None,
        precio_compra: Decimal | None = None,
        precio_venta: Decimal | None = None,
    ) -> DatosProductoCatalogo:
        """Modifica los datos y/o precios de un producto existente (CU 6.7 Variante B)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.GESTIONAR_PRODUCTOS)
        codigo_limpio = _normalizar_texto(codigo, "codigo", 64)

        if (
            nombre is None
            and categoria is None
            and talle is None
            and precio_compra is None
            and precio_venta is None
        ):
            raise ErrorDatosProductoInvalidos(
                "Debe proporcionar al menos un campo para modificar el producto."
            )

        nombre_limpio = (
            _normalizar_texto(nombre, "nombre", 200) if nombre is not None else None
        )
        categoria_limpia = (
            _normalizar_texto(categoria, "categoria", 100)
            if categoria is not None
            else None
        )
        talle_limpio = (
            _normalizar_texto(talle, "talle", 30) if talle is not None else None
        )
        compra_valida = (
            _normalizar_precio(precio_compra, "precio_compra")
            if precio_compra is not None
            else None
        )
        venta_valida = (
            _normalizar_precio(precio_venta, "precio_venta")
            if precio_venta is not None
            else None
        )

        def _operacion_modificar(sesion: Session) -> DatosProductoCatalogo:
            consulta = (
                select(Producto)
                .options(joinedload(Producto.stock))
                .where(Producto.codigo == codigo_limpio)
            )
            producto = sesion.scalar(consulta)
            if producto is None:
                raise ErrorProductoNoEncontrado(
                    f"No se encontro el producto con codigo '{codigo_limpio}'."
                )

            if nombre_limpio is not None:
                producto.nombre = nombre_limpio
            if categoria_limpia is not None:
                producto.categoria = categoria_limpia
            if talle_limpio is not None:
                producto.talle = talle_limpio
            if compra_valida is not None:
                producto.precio_compra = compra_valida
            if venta_valida is not None:
                producto.precio_venta = venta_valida

            producto.actualizado_en = _ahora_buenos_aires()
            sesion.flush()
            return _a_datos_producto(producto, incluir_precio_compra=True)

        modificado = self._persistencia.ejecutar_escritura(_operacion_modificar)
        logger.info(
            "Producto '%s' modificado por actor_id=%s.",
            modificado.codigo,
            actor_id,
        )
        return modificado

    def desactivar_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Desactiva un producto, pone su stock en cero y conserva su historial (CU 6.7 Variante C)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.GESTIONAR_PRODUCTOS)
        codigo_limpio = _normalizar_texto(codigo, "codigo", 64)

        def _operacion_desactivar(sesion: Session) -> DatosProductoCatalogo:
            consulta = (
                select(Producto)
                .options(joinedload(Producto.stock))
                .where(Producto.codigo == codigo_limpio)
            )
            producto = sesion.scalar(consulta)
            if producto is None:
                raise ErrorProductoNoEncontrado(
                    f"No se encontro el producto con codigo '{codigo_limpio}'."
                )

            ahora = _ahora_buenos_aires()
            producto.activo = False
            producto.actualizado_en = ahora

            if producto.stock is None:
                producto.stock = Stock(
                    codigo_producto=codigo_limpio,
                    cantidad=0,
                    actualizado_en=ahora,
                )
                sesion.add(producto.stock)
            else:
                producto.stock.cantidad = 0
                producto.stock.actualizado_en = ahora

            sesion.flush()
            return _a_datos_producto(producto, incluir_precio_compra=True)

        desactivado = self._persistencia.ejecutar_escritura(_operacion_desactivar)

        # Notificar / delegar en la interfaz GestionStock la puesta en cero del stock
        metodo_stock_cero = getattr(
            self._gestion_stock, "poner_stock_en_cero", None
        )
        if callable(metodo_stock_cero):
            metodo_stock_cero(codigo_limpio, actor_id=actor_id)

        logger.info(
            "Producto '%s' desactivado (stock en 0) por actor_id=%s.",
            desactivado.codigo,
            actor_id,
        )
        return desactivado

    def reactivar_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Reactiva manualmente un producto desactivado manteniendo su stock en cero."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.GESTIONAR_PRODUCTOS)
        codigo_limpio = _normalizar_texto(codigo, "codigo", 64)

        def _operacion_reactivar(sesion: Session) -> DatosProductoCatalogo:
            consulta = (
                select(Producto)
                .options(joinedload(Producto.stock))
                .where(Producto.codigo == codigo_limpio)
            )
            producto = sesion.scalar(consulta)
            if producto is None:
                raise ErrorProductoNoEncontrado(
                    f"No se encontro el producto con codigo '{codigo_limpio}'."
                )

            ahora = _ahora_buenos_aires()
            producto.activo = True
            producto.actualizado_en = ahora
            if producto.stock is None:
                producto.stock = Stock(
                    codigo_producto=codigo_limpio,
                    cantidad=0,
                    actualizado_en=ahora,
                )
                sesion.add(producto.stock)

            sesion.flush()
            return _a_datos_producto(producto, incluir_precio_compra=True)

        reactivado = self._persistencia.ejecutar_escritura(_operacion_reactivar)
        logger.info(
            "Producto '%s' reactivado por actor_id=%s.",
            reactivado.codigo,
            actor_id,
        )
        return reactivado

    def importar_coleccion(
        self,
        ruta_archivo: Path | str,
        *,
        actor_id: UUID,
        categoria_por_defecto: str | None = None,
        callback_progreso: Callable[[int, int], None] | None = None,
    ) -> ResumenImportacion:
        """Orquesta la importacion de una coleccion de proveedor (CU 6.6)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.IMPORTAR_COLECCION)

        resultado_analisis = self._analizador_archivos.analizar_archivo(
            ruta_archivo,
            categoria_por_defecto=categoria_por_defecto,
        )

        errores_totales: list[ErrorFilaImportacion] = list(resultado_analisis.errores)

        def _operacion_importar(sesion: Session) -> tuple[int, int]:
            creados = 0
            actualizados = 0
            ahora = _ahora_buenos_aires()
            codigos_nuevos: set[str] = set()

            total_registros = len(resultado_analisis.registros)

            # Pre-cargar en lotes los productos existentes para evitar miles de consultas a la base de datos
            codigos_unicos = list({
                reg.codigo.strip()
                for reg in resultado_analisis.registros
                if reg.codigo and reg.codigo.strip()
            })
            existentes_map: dict[str, Producto] = {}
            tamano_lote = 1000
            for i in range(0, len(codigos_unicos), tamano_lote):
                lote = codigos_unicos[i : i + tamano_lote]
                consulta_existentes = (
                    select(Producto)
                    .options(joinedload(Producto.stock))
                    .where(Producto.codigo.in_(lote))
                )
                for prod in sesion.scalars(consulta_existentes).unique().all():
                    existentes_map[prod.codigo] = prod

            for indice, reg in enumerate(resultado_analisis.registros, start=1):
                try:
                    codigo_val = _normalizar_texto(reg.codigo, "codigo", 64)
                    nombre_val = _normalizar_texto(reg.nombre, "nombre", 200)
                    categoria_val = _normalizar_texto(reg.categoria, "categoria", 100)
                    talle_val = _normalizar_texto(reg.talle, "talle", 30)
                    compra_val = _normalizar_precio(reg.precio_compra, "precio_compra")
                    venta_val = _normalizar_precio(reg.precio_venta, "precio_venta")
                except ErrorDatosProductoInvalidos as exc:
                    errores_totales.append(
                        ErrorFilaImportacion(
                            numero_fila=reg.numero_fila,
                            codigo_crudo=reg.codigo,
                            motivo=str(exc),
                        )
                    )
                    continue

                existente = existentes_map.get(codigo_val)
                if existente is None and codigo_val not in codigos_nuevos:
                    nuevo_prod = Producto(
                        codigo=codigo_val,
                        nombre=nombre_val,
                        categoria=categoria_val,
                        talle=talle_val,
                        precio_compra=compra_val,
                        precio_venta=venta_val,
                        activo=True,
                        actualizado_en=ahora,
                    )
                    nuevo_stk = Stock(
                        codigo_producto=codigo_val,
                        cantidad=0,
                        actualizado_en=ahora,
                    )
                    nuevo_prod.stock = nuevo_stk
                    sesion.add_all([nuevo_prod, nuevo_stk])
                    codigos_nuevos.add(codigo_val)
                    existentes_map[codigo_val] = nuevo_prod
                    creados += 1
                else:
                    if existente is None:
                        existente = existentes_map.get(codigo_val)
                    if existente is not None:
                        existente.nombre = nombre_val
                        existente.categoria = categoria_val
                        existente.talle = talle_val
                        existente.precio_compra = compra_val
                        existente.precio_venta = venta_val
                        existente.activo = True
                        existente.actualizado_en = ahora

                        if existente.stock is None:
                            nuevo_stk = Stock(
                                codigo_producto=codigo_val,
                                cantidad=0,
                                actualizado_en=ahora,
                            )
                            existente.stock = nuevo_stk
                            sesion.add(nuevo_stk)
                    actualizados += 1

                if (creados + actualizados) % 500 == 0:
                    sesion.flush()
                if callback_progreso is not None and indice % 500 == 0:
                    callback_progreso(indice, total_registros)

            sesion.flush()
            if callback_progreso is not None:
                callback_progreso(total_registros, total_registros)
            return creados, actualizados

        if resultado_analisis.registros:
            creados, actualizados = self._persistencia.ejecutar_escritura(
                _operacion_importar
            )
        else:
            creados, actualizados = 0, 0

        errores_totales.sort(key=lambda e: e.numero_fila)
        resumen = ResumenImportacion(
            creados=creados,
            actualizados=actualizados,
            con_error=len(errores_totales),
            errores=tuple(errores_totales),
        )
        logger.info(
            "Coleccion importada por actor_id=%s: creados=%d, actualizados=%d, con_error=%d.",
            actor_id,
            resumen.creados,
            resumen.actualizados,
            resumen.con_error,
        )
        return resumen
