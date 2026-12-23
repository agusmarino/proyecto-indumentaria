"""Persistencia de los datos comerciales y fiscales del negocio en base de datos."""

from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy.orm import Session

from acceso_datos import DatosNegocio, Persistencia, ahora_buenos_aires
from configuracion import Configuracion

ID_DATOS_NEGOCIO_SINGLETON = 1

_LIMITES_CAMPOS: tuple[tuple[str, str, int], ...] = (
    ("nombre_comercio", "Nombre de fantasía", 120),
    ("razon_social", "Razón social", 160),
    ("cuit", "CUIT comercial", 20),
    ("ingresos_brutos", "Ingresos Brutos (IIBB)", 60),
    ("inicio_actividades", "Inicio de Actividades", 20),
    ("domicilio", "Domicilio del local", 255),
    ("condicion_iva", "Condición frente al IVA", 60),
    ("leyenda_pie", "Leyenda al pie del ticket", 255),
)


@dataclass(frozen=True)
class DatosNegocioConfiguracion:
    """DTO inmutable con los datos del negocio persistidos en PostgreSQL."""

    nombre_comercio: str
    razon_social: str
    cuit: str
    domicilio: str
    condicion_iva: str
    leyenda_pie: str
    ingresos_brutos: str = ""
    inicio_actividades: str = ""
    actualizado_en: datetime | None = None


def _entidad_a_dto(entidad: DatosNegocio) -> DatosNegocioConfiguracion:
    return DatosNegocioConfiguracion(
        nombre_comercio=entidad.nombre_comercio,
        razon_social=entidad.razon_social,
        cuit=entidad.cuit,
        ingresos_brutos=entidad.ingresos_brutos,
        inicio_actividades=entidad.inicio_actividades,
        domicilio=entidad.domicilio,
        condicion_iva=entidad.condicion_iva,
        leyenda_pie=entidad.leyenda_pie,
        actualizado_en=entidad.actualizado_en,
    )


def _normalizar_datos(
    datos: DatosNegocioConfiguracion,
) -> DatosNegocioConfiguracion:
    limpios: dict[str, str] = {}
    for attr, etiqueta, limite in _LIMITES_CAMPOS:
        valor = str(getattr(datos, attr) or "").strip()
        if len(valor) > limite:
            raise ValueError(
                f"El campo '{etiqueta}' no puede superar los {limite} caracteres."
            )
        limpios[attr] = valor
    return DatosNegocioConfiguracion(
        nombre_comercio=limpios["nombre_comercio"],
        razon_social=limpios["razon_social"],
        cuit=limpios["cuit"],
        ingresos_brutos=limpios["ingresos_brutos"],
        inicio_actividades=limpios["inicio_actividades"],
        domicilio=limpios["domicilio"],
        condicion_iva=limpios["condicion_iva"],
        leyenda_pie=limpios["leyenda_pie"],
    )


def datos_negocio_desde_configuracion(
    cfg: Configuracion,
) -> DatosNegocioConfiguracion:
    """Construye el DTO de datos del negocio a partir de Configuracion (.env / defaults)."""
    return DatosNegocioConfiguracion(
        nombre_comercio=cfg.comercio_nombre,
        razon_social=cfg.comercio_razon_social,
        cuit=cfg.comercio_cuit,
        ingresos_brutos=cfg.comercio_ingresos_brutos,
        inicio_actividades=cfg.comercio_inicio_actividades,
        domicilio=cfg.comercio_domicilio,
        condicion_iva=cfg.comercio_condicion_iva,
        leyenda_pie=cfg.comercio_leyenda_pie,
    )


def aplicar_datos_negocio_en_configuracion(
    cfg: Configuracion,
    datos: DatosNegocioConfiguracion,
) -> Configuracion:
    """Devuelve una copia de Configuracion con los datos del negocio provenientes de la BD."""
    return replace(
        cfg,
        comercio_nombre=datos.nombre_comercio,
        comercio_razon_social=datos.razon_social,
        comercio_cuit=datos.cuit,
        comercio_ingresos_brutos=datos.ingresos_brutos,
        comercio_inicio_actividades=datos.inicio_actividades,
        comercio_domicilio=datos.domicilio,
        comercio_condicion_iva=datos.condicion_iva,
        comercio_leyenda_pie=datos.leyenda_pie,
    )


def obtener_datos_negocio(
    persistencia: Persistencia,
) -> DatosNegocioConfiguracion | None:
    """Lee la fila singleton de datos_negocio desde la base de datos activa."""
    with persistencia.sesion_lectura() as sesion:
        entidad = sesion.get(DatosNegocio, ID_DATOS_NEGOCIO_SINGLETON)
        if entidad is None:
            return None
        return _entidad_a_dto(entidad)


def guardar_datos_negocio(
    persistencia: Persistencia,
    datos: DatosNegocioConfiguracion,
) -> DatosNegocioConfiguracion:
    """Inserta o actualiza la fila singleton de datos_negocio en la base de datos."""
    normalizados = _normalizar_datos(datos)

    def _operacion(sesion: Session) -> DatosNegocioConfiguracion:
        ahora = ahora_buenos_aires()
        entidad = sesion.get(DatosNegocio, ID_DATOS_NEGOCIO_SINGLETON)
        if entidad is None:
            entidad = DatosNegocio(
                id=ID_DATOS_NEGOCIO_SINGLETON,
                nombre_comercio=normalizados.nombre_comercio,
                razon_social=normalizados.razon_social,
                cuit=normalizados.cuit,
                ingresos_brutos=normalizados.ingresos_brutos,
                inicio_actividades=normalizados.inicio_actividades,
                domicilio=normalizados.domicilio,
                condicion_iva=normalizados.condicion_iva,
                leyenda_pie=normalizados.leyenda_pie,
                actualizado_en=ahora,
            )
            sesion.add(entidad)
        else:
            entidad.nombre_comercio = normalizados.nombre_comercio
            entidad.razon_social = normalizados.razon_social
            entidad.cuit = normalizados.cuit
            entidad.ingresos_brutos = normalizados.ingresos_brutos
            entidad.inicio_actividades = normalizados.inicio_actividades
            entidad.domicilio = normalizados.domicilio
            entidad.condicion_iva = normalizados.condicion_iva
            entidad.leyenda_pie = normalizados.leyenda_pie
            entidad.actualizado_en = ahora
        sesion.flush()
        return _entidad_a_dto(entidad)

    return persistencia.ejecutar_escritura(_operacion)


def cargar_o_inicializar_datos_negocio(
    persistencia: Persistencia,
    cfg: Configuracion,
) -> Configuracion:
    """Carga datos_negocio desde la BD; si aun no existe la fila la siembra con los valores de .env."""
    existente = obtener_datos_negocio(persistencia)
    if existente is not None:
        return aplicar_datos_negocio_en_configuracion(cfg, existente)

    semilla = _normalizar_datos(datos_negocio_desde_configuracion(cfg))

    def _sembrar(sesion: Session) -> DatosNegocioConfiguracion:
        entidad = sesion.get(DatosNegocio, ID_DATOS_NEGOCIO_SINGLETON)
        if entidad is not None:
            return _entidad_a_dto(entidad)
        entidad = DatosNegocio(
            id=ID_DATOS_NEGOCIO_SINGLETON,
            nombre_comercio=semilla.nombre_comercio,
            razon_social=semilla.razon_social,
            cuit=semilla.cuit,
            ingresos_brutos=semilla.ingresos_brutos,
            inicio_actividades=semilla.inicio_actividades,
            domicilio=semilla.domicilio,
            condicion_iva=semilla.condicion_iva,
            leyenda_pie=semilla.leyenda_pie,
            actualizado_en=ahora_buenos_aires(),
        )
        sesion.add(entidad)
        sesion.flush()
        return _entidad_a_dto(entidad)

    guardado = persistencia.ejecutar_escritura(_sembrar)
    return aplicar_datos_negocio_en_configuracion(cfg, guardado)
