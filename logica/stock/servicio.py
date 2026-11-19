"""Implementacion del servicio de Stock: ajustes, carga inicial y recepcion de mercaderia (CU 6.8 y 6.9)."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from acceso_datos import Ajuste, ItemRecepcion, Persistencia, Producto, Recepcion, Stock
from configuracion import ZONA_HORARIA
from logica.stock.errores import (
    ErrorBoletaDuplicada,
    ErrorDatosStockInvalidos,
    ErrorProductoInexistenteEnRecepcion,
    ErrorProductoStockNoEncontrado,
    ErrorStockInsuficiente,
)
from logica.stock.modelos import (
    DatosAjusteStock,
    DatosAltaProductoRecepcion,
    DatosRecepcion,
    EstadoProductoRecepcion,
    ItemCargaInicial,
    ItemRecepcionEntrada,
    ItemRecepcionRegistrado,
)
from logica.stock.protocolo import AltaProductoCatalogo
from logica.usuarios import GestionUsuarios, Permiso

logger = logging.getLogger("indumentaria.logica.stock")

_CUANTIZACION_PRECIO = Decimal("0.01")
_MOTIVO_CARGA_INICIAL_POR_DEFECTO = "Carga inicial"


def _ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def _normalizar_texto(valor: str, nombre_campo: str, largo_maximo: int) -> str:
    """Valida que un campo de texto sea una cadena no vacia dentro del largo permitido."""
    if not isinstance(valor, str):
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' debe ser una cadena de texto."
        )
    limpio = valor.strip()
    if not limpio:
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' es obligatorio y no puede estar vacio."
        )
    if len(limpio) > largo_maximo:
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' no puede superar los {largo_maximo} caracteres."
        )
    return limpio


def _validar_entero_no_negativo(valor: int, nombre_campo: str) -> int:
    """Valida que la cantidad sea un numero entero mayor o igual a cero (CU 6.9 Extension 4a)."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' debe ser un numero entero."
        )
    if valor < 0:
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' no puede ser negativo."
        )
    return valor


def _validar_entero_positivo(valor: int, nombre_campo: str) -> int:
    """Valida que la cantidad sea un numero entero estrictamente mayor a cero."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' debe ser un numero entero."
        )
    if valor <= 0:
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' debe ser mayor a cero."
        )
    return valor


def _validar_fecha(valor: date, nombre_campo: str) -> date:
    """Valida que el valor sea una instancia de ``datetime.date`` (y no ``datetime``)."""
    if isinstance(valor, datetime) or not isinstance(valor, date):
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' debe ser una fecha valida (datetime.date)."
        )
    return valor


def _normalizar_precio(valor: Decimal, nombre_campo: str) -> Decimal:
    """Valida que un precio sea un Decimal no negativo (prohibiendo float)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' no contiene un importe Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_PRECIO)
    except InvalidOperation as exc:
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' excede la precision permitida."
        ) from exc

    if cuantizado < Decimal("0.00"):
        raise ErrorDatosStockInvalidos(
            f"El campo '{nombre_campo}' no puede ser negativo."
        )
    return cuantizado


def _validar_datos_alta_recepcion(
    datos: DatosAltaProductoRecepcion,
) -> DatosAltaProductoRecepcion:
    """Valida y normaliza los datos adicionales para el alta en el momento (CU 6.8 Extension 4a)."""
    if not isinstance(datos, DatosAltaProductoRecepcion):
        raise ErrorDatosStockInvalidos(
            "Los datos de alta deben ser una instancia de DatosAltaProductoRecepcion."
        )
    return DatosAltaProductoRecepcion(
        nombre=_normalizar_texto(datos.nombre, "nombre", 200),
        categoria=_normalizar_texto(datos.categoria, "categoria", 100),
        talle=_normalizar_texto(datos.talle, "talle", 30),
        precio_venta=_normalizar_precio(datos.precio_venta, "precio_venta"),
        precio_compra=_normalizar_precio(datos.precio_compra, "precio_compra"),
    )


class ServicioStock:
    """Implementacion de la interfaz ``GestionStock`` (CU 6.8 y 6.9)."""

    def __init__(
        self,
        persistencia: Persistencia,
        gestion_usuarios: GestionUsuarios,
        catalogo: AltaProductoCatalogo | None = None,
    ) -> None:
        self._persistencia = persistencia
        self._gestion_usuarios = gestion_usuarios
        self._catalogo = catalogo

    def configurar_catalogo(self, catalogo: AltaProductoCatalogo) -> None:
        """Vincula el componente de Catalogo para delegar altas de productos en recepciones (CU 6.8 Extension 4a)."""
        self._catalogo = catalogo

    def obtener_stock_actual(
        self,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> int:
        """Devuelve la cantidad de stock disponible para un codigo de producto (CU 6.9 paso 3)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.CONSULTAR_CATALOGO)
        codigo_limpio = _normalizar_texto(codigo_producto, "codigo_producto", 64)

        with self._persistencia.sesion_lectura() as sesion:
            consulta = (
                select(Producto)
                .options(joinedload(Producto.stock))
                .where(Producto.codigo == codigo_limpio)
            )
            producto = sesion.scalar(consulta)
            if producto is None:
                raise ErrorProductoStockNoEncontrado(
                    f"El producto con codigo '{codigo_limpio}' no existe en el catalogo."
                )
            return producto.stock.cantidad if producto.stock is not None else 0

    def ajustar_stock(
        self,
        codigo_producto: str,
        cantidad_nueva: int,
        motivo: str = "",
        *,
        actor_id: UUID,
        es_carga_inicial: bool = False,
    ) -> DatosAjusteStock:
        """Actualiza el stock de un producto a la cantidad indicada y registra el ajuste (CU 6.9)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.AJUSTAR_STOCK)

        codigo_limpio = _normalizar_texto(codigo_producto, "codigo_producto", 64)
        cantidad_valida = _validar_entero_no_negativo(cantidad_nueva, "cantidad_nueva")
        carga_inicial_bool = bool(es_carga_inicial)

        if not isinstance(motivo, str):
            raise ErrorDatosStockInvalidos(
                "El campo 'motivo' debe ser una cadena de texto."
            )
        motivo_texto = motivo.strip()
        if carga_inicial_bool and not motivo_texto:
            motivo_texto = _MOTIVO_CARGA_INICIAL_POR_DEFECTO
        motivo_limpio = _normalizar_texto(motivo_texto, "motivo", 255)

        def _operacion_ajustar(sesion: Session) -> DatosAjusteStock:
            return self._aplicar_ajuste_en_sesion(
                sesion=sesion,
                codigo_limpio=codigo_limpio,
                cantidad_valida=cantidad_valida,
                motivo_limpio=motivo_limpio,
                es_carga_inicial=carga_inicial_bool,
                actor_id=actor_id,
            )

        resultado = self._persistencia.ejecutar_escritura(_operacion_ajustar)
        logger.info(
            "Ajuste de stock registrado para '%s': %d -> %d (carga_inicial=%s, reactivado=%s) por actor_id=%s.",
            resultado.codigo_producto,
            resultado.cantidad_anterior,
            resultado.cantidad_nueva,
            resultado.es_carga_inicial,
            resultado.producto_reactivado,
            actor_id,
        )
        return resultado

    def cargar_stock_inicial(
        self,
        items: Sequence[ItemCargaInicial],
        *,
        actor_id: UUID,
    ) -> list[DatosAjusteStock]:
        """Realiza la carga inicial de stock para uno o varios productos (CU 6.9 Extension 3a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.AJUSTAR_STOCK)

        if not items:
            raise ErrorDatosStockInvalidos(
                "Debe indicar al menos un producto para realizar la carga inicial de stock."
            )

        items_validados: list[tuple[str, int, str]] = []
        for item in items:
            if not isinstance(item, ItemCargaInicial):
                raise ErrorDatosStockInvalidos(
                    "Cada elemento de la carga inicial debe ser una instancia de ItemCargaInicial."
                )
            codigo_limpio = _normalizar_texto(
                item.codigo_producto, "codigo_producto", 64
            )
            cantidad_valida = _validar_entero_no_negativo(item.cantidad, "cantidad")
            if not isinstance(item.motivo, str):
                raise ErrorDatosStockInvalidos(
                    "El campo 'motivo' debe ser una cadena de texto."
                )
            texto_motivo = item.motivo.strip() or _MOTIVO_CARGA_INICIAL_POR_DEFECTO
            motivo_limpio = _normalizar_texto(texto_motivo, "motivo", 255)
            items_validados.append((codigo_limpio, cantidad_valida, motivo_limpio))

        def _operacion_carga_inicial(sesion: Session) -> list[DatosAjusteStock]:
            resultados: list[DatosAjusteStock] = []
            for codigo_limpio, cantidad_valida, motivo_limpio in items_validados:
                ajuste_dto = self._aplicar_ajuste_en_sesion(
                    sesion=sesion,
                    codigo_limpio=codigo_limpio,
                    cantidad_valida=cantidad_valida,
                    motivo_limpio=motivo_limpio,
                    es_carga_inicial=True,
                    actor_id=actor_id,
                )
                resultados.append(ajuste_dto)
            return resultados

        ajustes = self._persistencia.ejecutar_escritura(_operacion_carga_inicial)
        logger.info(
            "Carga inicial de stock completada para %d producto(s) por actor_id=%s.",
            len(ajustes),
            actor_id,
        )
        return ajustes

    def identificar_producto_recepcion(
        self,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> EstadoProductoRecepcion:
        """Identifica un codigo de producto al cargarlo en una recepcion de mercaderia (CU 6.8 paso 4 y Extension 4a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REGISTRAR_RECEPCION)
        codigo_limpio = _normalizar_texto(codigo_producto, "codigo_producto", 64)

        with self._persistencia.sesion_lectura() as sesion:
            consulta = (
                select(Producto)
                .options(joinedload(Producto.stock))
                .where(Producto.codigo == codigo_limpio)
            )
            producto = sesion.scalar(consulta)
            if producto is None:
                return EstadoProductoRecepcion(
                    codigo=codigo_limpio,
                    existe=False,
                    activo=False,
                )

            stock_actual = (
                producto.stock.cantidad if producto.stock is not None else 0
            )
            return EstadoProductoRecepcion(
                codigo=producto.codigo,
                existe=True,
                activo=producto.activo,
                nombre=producto.nombre,
                categoria=producto.categoria,
                talle=producto.talle,
                precio_venta=producto.precio_venta,
                stock_actual=stock_actual,
            )

    def registrar_recepcion(
        self,
        proveedor: str,
        numero_boleta: str,
        fecha_boleta: date,
        items: Sequence[ItemRecepcionEntrada],
        *,
        actor_id: UUID,
        catalogo: AltaProductoCatalogo | None = None,
    ) -> DatosRecepcion:
        """Registra la recepcion de mercaderia por boleta de proveedor y suma el stock (CU 6.8)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REGISTRAR_RECEPCION)

        proveedor_limpio = _normalizar_texto(proveedor, "proveedor", 120)
        boleta_limpia = _normalizar_texto(numero_boleta, "numero_boleta", 60)
        fecha_valida = _validar_fecha(fecha_boleta, "fecha_boleta")

        if not items:
            raise ErrorDatosStockInvalidos(
                "La recepcion de mercaderia debe incluir al menos un item."
            )

        items_limpios: list[tuple[str, int, DatosAltaProductoRecepcion | None]] = []
        datos_alta_por_codigo: dict[str, DatosAltaProductoRecepcion] = {}

        for item in items:
            if not isinstance(item, ItemRecepcionEntrada):
                raise ErrorDatosStockInvalidos(
                    "Cada item de la recepcion debe ser una instancia de ItemRecepcionEntrada."
                )
            codigo_limpio = _normalizar_texto(
                item.codigo_producto, "codigo_producto", 64
            )
            cantidad_valida = _validar_entero_positivo(item.cantidad, "cantidad")
            datos_alta_validos = (
                _validar_datos_alta_recepcion(item.datos_alta)
                if item.datos_alta is not None
                else None
            )
            if (
                datos_alta_validos is not None
                and codigo_limpio not in datos_alta_por_codigo
            ):
                datos_alta_por_codigo[codigo_limpio] = datos_alta_validos
            items_limpios.append((codigo_limpio, cantidad_valida, datos_alta_validos))

        codigos_unicos = list(dict.fromkeys(c for c, _, _ in items_limpios))

        # Pre-validacion en lectura para garantizar atomicidad antes de crear productos en Catalogo
        with self._persistencia.sesion_lectura() as sesion:
            self._verificar_boleta_no_duplicada(
                sesion, proveedor_limpio, boleta_limpia
            )
            consulta_existentes = select(Producto.codigo).where(
                Producto.codigo.in_(codigos_unicos)
            )
            codigos_existentes = set(sesion.scalars(consulta_existentes).all())

        codigos_nuevos = [c for c in codigos_unicos if c not in codigos_existentes]

        for codigo_faltante in codigos_nuevos:
            if codigo_faltante not in datos_alta_por_codigo:
                logger.warning(
                    "Recepcion rechazada (CU 6.8 Extension 4a): el codigo '%s' no existe y no se suministraron datos de alta.",
                    codigo_faltante,
                )
                raise ErrorProductoInexistenteEnRecepcion(codigo_faltante)

        catalogo_activo = catalogo if catalogo is not None else self._catalogo
        if codigos_nuevos and catalogo_activo is None:
            raise ErrorDatosStockInvalidos(
                "Se requiere una instancia de Catalogo (AltaProductoCatalogo) para dar de alta codigos inexistentes en la recepcion."
            )

        # Extension 4a: dar de alta en el momento los codigos inexistentes mediante Catalogo
        codigos_creados_en_recepcion: set[str] = set()
        if codigos_nuevos and catalogo_activo is not None:
            for codigo_nuevo in codigos_nuevos:
                datos_alta = datos_alta_por_codigo[codigo_nuevo]
                catalogo_activo.crear_producto(
                    codigo=codigo_nuevo,
                    nombre=datos_alta.nombre,
                    categoria=datos_alta.categoria,
                    talle=datos_alta.talle,
                    precio_compra=datos_alta.precio_compra,
                    precio_venta=datos_alta.precio_venta,
                    actor_id=actor_id,
                )
                codigos_creados_en_recepcion.add(codigo_nuevo)

        def _operacion_recepcion(sesion: Session) -> DatosRecepcion:
            self._verificar_boleta_no_duplicada(
                sesion, proveedor_limpio, boleta_limpia
            )

            ahora = _ahora_buenos_aires()
            nueva_recepcion = Recepcion(
                proveedor=proveedor_limpio,
                numero_boleta=boleta_limpia,
                fecha_boleta=fecha_valida,
                usuario_id=actor_id,
                creado_en=ahora,
            )
            sesion.add(nueva_recepcion)
            sesion.flush()

            items_registrados: list[ItemRecepcionRegistrado] = []
            codigos_reactivados_en_boleta: set[str] = set()

            for codigo_item, cantidad_item, _ in items_limpios:
                consulta_prod = (
                    select(Producto)
                    .options(joinedload(Producto.stock))
                    .where(Producto.codigo == codigo_item)
                )
                producto = sesion.scalar(consulta_prod)
                if producto is None:
                    raise ErrorProductoInexistenteEnRecepcion(codigo_item)

                # Extension 4b: si el producto estaba desactivado, se reactiva automaticamente
                fue_reactivado = False
                if not producto.activo:
                    producto.activo = True
                    producto.actualizado_en = ahora
                    codigos_reactivados_en_boleta.add(codigo_item)
                    fue_reactivado = True
                elif codigo_item in codigos_reactivados_en_boleta:
                    fue_reactivado = True

                if producto.stock is None:
                    nuevo_stk = Stock(
                        codigo_producto=codigo_item,
                        cantidad=cantidad_item,
                        actualizado_en=ahora,
                    )
                    producto.stock = nuevo_stk
                    sesion.add(nuevo_stk)
                else:
                    producto.stock.cantidad += cantidad_item
                    producto.stock.actualizado_en = ahora

                renglon = ItemRecepcion(
                    recepcion_id=nueva_recepcion.id,
                    codigo_producto=codigo_item,
                    cantidad=cantidad_item,
                )
                sesion.add(renglon)
                sesion.flush()

                items_registrados.append(
                    ItemRecepcionRegistrado(
                        id=renglon.id,
                        codigo_producto=codigo_item,
                        cantidad=cantidad_item,
                        stock_resultante=producto.stock.cantidad,
                        producto_creado=codigo_item in codigos_creados_en_recepcion,
                        producto_reactivado=fue_reactivado,
                    )
                )

            return DatosRecepcion(
                id=nueva_recepcion.id,
                proveedor=nueva_recepcion.proveedor,
                numero_boleta=nueva_recepcion.numero_boleta,
                fecha_boleta=nueva_recepcion.fecha_boleta,
                usuario_id=nueva_recepcion.usuario_id,
                creado_en=nueva_recepcion.creado_en,
                items=tuple(items_registrados),
            )

        recepcion_registrada = self._persistencia.ejecutar_escritura(
            _operacion_recepcion
        )
        logger.info(
            "Recepcion de mercaderia registrada (boleta='%s', proveedor='%s', items=%d, nuevos=%d) por actor_id=%s.",
            recepcion_registrada.numero_boleta,
            recepcion_registrada.proveedor,
            len(recepcion_registrada.items),
            len(codigos_creados_en_recepcion),
            actor_id,
        )
        return recepcion_registrada

    def poner_stock_en_cero(
        self,
        codigo_producto: str,
        *,
        actor_id: UUID | None = None,
    ) -> None:
        """Pone en cero el stock de un producto (invocado al desactivar un producto en Catalogo, CU 6.7 Variante C)."""
        if actor_id is not None:
            self._gestion_usuarios.exigir_permiso(
                actor_id, Permiso.GESTIONAR_PRODUCTOS
            )
        codigo_limpio = _normalizar_texto(codigo_producto, "codigo_producto", 64)

        def _operacion_cero(sesion: Session) -> None:
            ahora = _ahora_buenos_aires()
            stk = sesion.scalar(
                select(Stock)
                .where(Stock.codigo_producto == codigo_limpio)
                .with_for_update()
            )
            if stk is not None:
                stk.cantidad = 0
                stk.actualizado_en = ahora
                sesion.flush()

        self._persistencia.ejecutar_escritura(_operacion_cero)
        logger.info(
            "Stock puesto en cero para el codigo '%s' (actor_id=%s).",
            codigo_limpio,
            actor_id,
        )

    def descontar_stock(
        self,
        items: Sequence[tuple[str, int]],
        *,
        actor_id: UUID,
    ) -> None:
        """Descuenta unidades del stock para los codigos indicados (invocado por Ventas, CU 6.1 y 6.2)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)

        if not items:
            raise ErrorDatosStockInvalidos(
                "Debe indicar al menos un item para descontar stock."
            )

        acumulado_por_codigo: dict[str, int] = {}
        for codigo, cantidad in items:
            codigo_limpio = _normalizar_texto(codigo, "codigo_producto", 64)
            cantidad_valida = _validar_entero_positivo(cantidad, "cantidad")
            acumulado_por_codigo[codigo_limpio] = (
                acumulado_por_codigo.get(codigo_limpio, 0) + cantidad_valida
            )

        def _operacion_descontar(sesion: Session) -> None:
            ahora = _ahora_buenos_aires()
            for codigo_limpio in sorted(acumulado_por_codigo):
                cantidad_total = acumulado_por_codigo[codigo_limpio]
                producto = sesion.scalar(
                    select(Producto)
                    .where(Producto.codigo == codigo_limpio)
                    .with_for_update()
                )
                if producto is None or not producto.activo:
                    raise ErrorProductoStockNoEncontrado(
                        f"El producto con codigo '{codigo_limpio}' no existe o esta desactivado."
                    )
                stk = sesion.scalar(
                    select(Stock)
                    .where(Stock.codigo_producto == codigo_limpio)
                    .with_for_update()
                )
                disponible = stk.cantidad if stk is not None else 0
                if disponible <= 0 or disponible < cantidad_total:
                    raise ErrorStockInsuficiente(
                        codigo_producto=codigo_limpio,
                        stock_disponible=disponible,
                        cantidad_solicitada=cantidad_total,
                    )
                assert stk is not None
                stk.cantidad = disponible - cantidad_total
                stk.actualizado_en = ahora
            sesion.flush()

        self._persistencia.ejecutar_escritura(_operacion_descontar)
        logger.info(
            "Stock descontado para %d codigo(s) por actor_id=%s.",
            len(acumulado_por_codigo),
            actor_id,
        )

    def reponer_stock(
        self,
        items: Sequence[tuple[str, int]],
        *,
        actor_id: UUID,
    ) -> None:
        """Repone unidades al stock para los codigos indicados (invocado por Ventas en cambios y anulaciones, CU 6.2 y 6.10)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)

        if not items:
            raise ErrorDatosStockInvalidos(
                "Debe indicar al menos un item para reponer stock."
            )

        acumulado_por_codigo: dict[str, int] = {}
        for codigo, cantidad in items:
            codigo_limpio = _normalizar_texto(codigo, "codigo_producto", 64)
            cantidad_valida = _validar_entero_positivo(cantidad, "cantidad")
            acumulado_por_codigo[codigo_limpio] = (
                acumulado_por_codigo.get(codigo_limpio, 0) + cantidad_valida
            )

        def _operacion_reponer(sesion: Session) -> None:
            ahora = _ahora_buenos_aires()
            for codigo_limpio in sorted(acumulado_por_codigo):
                cantidad_total = acumulado_por_codigo[codigo_limpio]
                producto = sesion.scalar(
                    select(Producto)
                    .where(Producto.codigo == codigo_limpio)
                    .with_for_update()
                )
                if producto is None:
                    raise ErrorProductoStockNoEncontrado(
                        f"El producto con codigo '{codigo_limpio}' no existe en el catalogo."
                    )
                stk = sesion.scalar(
                    select(Stock)
                    .where(Stock.codigo_producto == codigo_limpio)
                    .with_for_update()
                )
                if stk is None:
                    nuevo_stk = Stock(
                        codigo_producto=codigo_limpio,
                        cantidad=cantidad_total,
                        actualizado_en=ahora,
                    )
                    sesion.add(nuevo_stk)
                else:
                    stk.cantidad += cantidad_total
                    stk.actualizado_en = ahora
            sesion.flush()

        self._persistencia.ejecutar_escritura(_operacion_reponer)
        logger.info(
            "Stock repuesto para %d codigo(s) por actor_id=%s.",
            len(acumulado_por_codigo),
            actor_id,
        )

    def _aplicar_ajuste_en_sesion(
        self,
        *,
        sesion: Session,
        codigo_limpio: str,
        cantidad_valida: int,
        motivo_limpio: str,
        es_carga_inicial: bool,
        actor_id: UUID,
    ) -> DatosAjusteStock:
        """Aplica el ajuste de stock y persiste el registro de Ajuste dentro de una sesion activa."""
        producto = sesion.scalar(
            select(Producto)
            .where(Producto.codigo == codigo_limpio)
            .with_for_update()
        )
        if producto is None:
            logger.warning(
                "Rechazo de ajuste de stock (CU 6.9 Extension 2a): el codigo '%s' no existe.",
                codigo_limpio,
            )
            raise ErrorProductoStockNoEncontrado(
                f"El producto con codigo '{codigo_limpio}' no existe en el catalogo."
            )

        stk = sesion.scalar(
            select(Stock)
            .where(Stock.codigo_producto == codigo_limpio)
            .with_for_update()
        )

        ahora = _ahora_buenos_aires()
        producto_reactivado = False
        if not producto.activo:
            producto.activo = True
            producto.actualizado_en = ahora
            producto_reactivado = True

        cantidad_anterior = stk.cantidad if stk is not None else 0

        if stk is None:
            nuevo_stock = Stock(
                codigo_producto=codigo_limpio,
                cantidad=cantidad_valida,
                actualizado_en=ahora,
            )
            sesion.add(nuevo_stock)
        else:
            stk.cantidad = cantidad_valida
            stk.actualizado_en = ahora

        registro_ajuste = Ajuste(
            codigo_producto=codigo_limpio,
            cantidad_anterior=cantidad_anterior,
            cantidad_nueva=cantidad_valida,
            motivo=motivo_limpio,
            es_carga_inicial=es_carga_inicial,
            usuario_id=actor_id,
            creado_en=ahora,
        )
        sesion.add(registro_ajuste)
        sesion.flush()

        return DatosAjusteStock(
            id=registro_ajuste.id,
            codigo_producto=registro_ajuste.codigo_producto,
            cantidad_anterior=registro_ajuste.cantidad_anterior,
            cantidad_nueva=registro_ajuste.cantidad_nueva,
            motivo=registro_ajuste.motivo,
            es_carga_inicial=registro_ajuste.es_carga_inicial,
            usuario_id=registro_ajuste.usuario_id,
            creado_en=registro_ajuste.creado_en,
            producto_reactivado=producto_reactivado,
        )

    @staticmethod
    def _verificar_boleta_no_duplicada(
        sesion: Session,
        proveedor: str,
        numero_boleta: str,
    ) -> None:
        """Verifica que no exista otra recepcion registrada para el mismo proveedor y numero de boleta."""
        consulta = select(Recepcion.id).where(
            func.lower(Recepcion.proveedor) == proveedor.lower(),
            func.lower(Recepcion.numero_boleta) == numero_boleta.lower(),
        )
        existente = sesion.scalar(consulta)
        if existente is not None:
            logger.warning(
                "Rechazo de recepcion por boleta duplicada: proveedor='%s', numero_boleta='%s'.",
                proveedor,
                numero_boleta,
            )
            raise ErrorBoletaDuplicada(
                f"Ya existe una recepcion registrada para el proveedor '{proveedor}' "
                f"con el numero de boleta '{numero_boleta}'."
            )
