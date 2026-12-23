"""Pruebas unitarias para la paginacion SQL (LIMIT/OFFSET) en Catalogo."""

from contextlib import contextmanager
from datetime import datetime, UTC
from decimal import Decimal
import math
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication

from logica.catalogo import (
    DatosProductoCatalogo,
    PaginaProductosCatalogo,
    ServicioCatalogo,
)
from logica.usuarios import DatosUsuario, RolUsuario
from ui.contexto import ContextoServiciosUI
from ui.pantalla_consulta_catalogo import PantallaConsultarCatalogo
from ui.pantalla_gestionar_productos import PantallaGestionarProductos


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    instancia = QApplication.instance()
    if instancia is None:
        instancia = QApplication([])
    return instancia


def _crear_producto_prueba(indice: int) -> DatosProductoCatalogo:
    return DatosProductoCatalogo(
        codigo=f"ART-{indice:03d}",
        nombre=f"Producto {indice}",
        categoria="Indumentaria",
        talle="M",
        precio_venta=Decimal("1500.00") + Decimal(indice * 10),
        precio_compra=Decimal("800.00") + Decimal(indice * 5),
        stock=10 + indice,
        activo=True,
        actualizado_en=datetime.now(UTC),
    )


def _crear_usuario_prueba(
    rol: RolUsuario = RolUsuario.ADMINISTRADOR,
) -> DatosUsuario:
    return DatosUsuario(
        id=uuid4(),
        identificador="admin" if rol == RolUsuario.ADMINISTRADOR else "vend",
        nombre="Usuario Prueba",
        rol=rol,
        activo=True,
        creado_en=datetime.now(UTC),
    )


class _CatalogoPaginadoEnMemoria:
    """Doble de prueba que simula LIMIT/OFFSET en SQL y cuenta llamadas."""

    def __init__(self, productos: list[DatosProductoCatalogo]) -> None:
        self.productos = productos
        self.llamadas_paginadas: list[tuple[str, bool, int, int]] = []
        self.llamadas_completas: int = 0

    def consultar_productos(self, **_kwargs: object) -> list[DatosProductoCatalogo]:
        self.llamadas_completas += 1
        return list(self.productos)

    def consultar_productos_paginado(
        self,
        criterio: str = "",
        *,
        actor_id: object,
        incluir_desactivados: bool = False,
        pagina: int = 1,
        tamano_pagina: int = 20,
    ) -> PaginaProductosCatalogo:
        _ = actor_id
        self.llamadas_paginadas.append(
            (criterio, incluir_desactivados, pagina, tamano_pagina)
        )
        filtrados = [
            p
            for p in self.productos
            if (incluir_desactivados or p.activo)
            and (
                not criterio.strip()
                or criterio.strip().lower() in p.codigo.lower()
                or criterio.strip().lower() in p.nombre.lower()
            )
        ]
        total = len(filtrados)
        if total == 0:
            return PaginaProductosCatalogo(
                items=(), total=0, pagina=1, tamano_pagina=tamano_pagina
            )
        total_paginas = max(1, math.ceil(total / tamano_pagina))
        pagina_efectiva = max(1, min(pagina, total_paginas))
        inicio = (pagina_efectiva - 1) * tamano_pagina
        return PaginaProductosCatalogo(
            items=tuple(filtrados[inicio : inicio + tamano_pagina]),
            total=total,
            pagina=pagina_efectiva,
            tamano_pagina=tamano_pagina,
        )


def test_paginacion_al_presionar_mostrar_todos(qapp: QApplication) -> None:
    """Verifica que 'Mostrar todos' use consultar_productos_paginado sin traer todo el catalogo."""
    _ = qapp
    catalogo = _CatalogoPaginadoEnMemoria(
        [_crear_producto_prueba(i) for i in range(1, 56)]
    )
    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = catalogo

    pantalla = PantallaConsultarCatalogo(
        contexto, _crear_usuario_prueba(RolUsuario.ADMINISTRADOR)
    )

    assert pantalla.total_productos == 0
    assert len(pantalla.productos_mostrados) == 0
    assert pantalla.tabla_productos.rowCount() == 0
    assert not pantalla.boton_anterior_pagina.isEnabled()
    assert not pantalla.boton_siguiente_pagina.isEnabled()

    pantalla.boton_limpiar.click()

    assert catalogo.llamadas_completas == 0
    assert catalogo.llamadas_paginadas[-1] == ("", False, 1, 20)
    assert pantalla.total_productos == 55
    assert len(pantalla.productos_mostrados) == 20
    assert len(pantalla.productos_totales) == 20
    assert pantalla.tabla_productos.rowCount() == 20
    assert pantalla.pagina_actual == 1
    assert pantalla.total_paginas == 3
    assert "Página 1 de 3" in pantalla.etiqueta_paginacion.text()
    assert "55" in pantalla.etiqueta_conteo_total.text()
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-001"
    assert pantalla.tabla_productos.item(19, 0).text() == "ART-020"

    pantalla.boton_siguiente_pagina.click()
    assert catalogo.llamadas_paginadas[-1] == ("", False, 2, 20)
    assert pantalla.pagina_actual == 2
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-021"
    assert pantalla.tabla_productos.item(19, 0).text() == "ART-040"

    pantalla.boton_ultima_pagina.click()
    assert catalogo.llamadas_paginadas[-1] == ("", False, 3, 20)
    assert pantalla.pagina_actual == 3
    assert len(pantalla.productos_mostrados) == 15
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-041"
    assert pantalla.tabla_productos.item(14, 0).text() == "ART-055"
    assert not pantalla.boton_siguiente_pagina.isEnabled()

    pantalla.boton_primera_pagina.click()
    assert pantalla.pagina_actual == 1
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-001"
    assert catalogo.llamadas_completas == 0


def test_cambiar_filas_por_pagina(qapp: QApplication) -> None:
    """Verifica que al cambiar 'Filas por pagina' se consulte SQL con el nuevo tamano."""
    _ = qapp
    catalogo = _CatalogoPaginadoEnMemoria(
        [_crear_producto_prueba(i) for i in range(1, 45)]
    )
    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = catalogo

    pantalla = PantallaConsultarCatalogo(
        contexto, _crear_usuario_prueba(RolUsuario.VENDEDOR)
    )
    pantalla.limpiar_busqueda()
    assert pantalla.total_paginas == 3
    assert pantalla.tabla_productos.rowCount() == 20

    pantalla.combo_tamano_pagina.setCurrentText("10")
    assert catalogo.llamadas_paginadas[-1] == ("", False, 1, 10)
    assert pantalla.total_paginas == 5
    assert pantalla.tabla_productos.rowCount() == 10

    pantalla.combo_tamano_pagina.setCurrentText("50")
    assert catalogo.llamadas_paginadas[-1] == ("", False, 1, 50)
    assert pantalla.total_paginas == 1
    assert pantalla.tabla_productos.rowCount() == 44
    assert not pantalla.boton_siguiente_pagina.isEnabled()
    assert catalogo.llamadas_completas == 0


def test_busqueda_especifica_un_solo_resultado(qapp: QApplication) -> None:
    """Verifica que una busqueda con un unico producto mantenga 1 fila y botones inactivos."""
    _ = qapp
    catalogo = _CatalogoPaginadoEnMemoria([_crear_producto_prueba(1)])
    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = catalogo

    pantalla = PantallaConsultarCatalogo(
        contexto, _crear_usuario_prueba(RolUsuario.ADMINISTRADOR)
    )
    pantalla.campo_criterio.setText("ART-001")
    resultados = pantalla.buscar_productos()

    assert len(resultados) == 1
    assert pantalla.total_productos == 1
    assert pantalla.tabla_productos.rowCount() == 1
    assert pantalla.total_paginas == 1
    assert not pantalla.boton_anterior_pagina.isEnabled()
    assert not pantalla.boton_siguiente_pagina.isEnabled()
    assert "Se encontraron 1 producto(s)." in pantalla.etiqueta_estado.text()
    assert catalogo.llamadas_completas == 0


def test_busqueda_sin_resultados(qapp: QApplication) -> None:
    """Verifica el comportamiento cuando no hay resultados."""
    _ = qapp
    catalogo = _CatalogoPaginadoEnMemoria([])
    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = catalogo

    pantalla = PantallaConsultarCatalogo(
        contexto, _crear_usuario_prueba(RolUsuario.ADMINISTRADOR)
    )
    pantalla.campo_criterio.setText("INEXISTENTE")
    resultados = pantalla.buscar_productos()

    assert resultados == []
    assert pantalla.total_productos == 0
    assert pantalla.tabla_productos.rowCount() == 0
    assert pantalla.total_paginas == 1
    assert not pantalla.boton_anterior_pagina.isEnabled()
    assert not pantalla.boton_siguiente_pagina.isEnabled()
    assert "No se encontraron productos" in pantalla.etiqueta_estado.text()


def test_gestionar_productos_paginacion_sql(qapp: QApplication) -> None:
    """Verifica que PantallaGestionarProductos pagine con LIMIT/OFFSET y reinicie al filtrar."""
    _ = qapp
    catalogo = _CatalogoPaginadoEnMemoria(
        [_crear_producto_prueba(i) for i in range(1, 52)]
    )
    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = catalogo

    pantalla = PantallaGestionarProductos(
        contexto, _crear_usuario_prueba(RolUsuario.ADMINISTRADOR)
    )
    pantalla.cargar_catalogo()

    assert catalogo.llamadas_completas == 0
    assert catalogo.llamadas_paginadas[-1] == ("", True, 1, 20)
    assert pantalla.total_productos == 51
    assert pantalla.tabla_productos.rowCount() == 20
    assert pantalla.total_paginas == 3
    assert "Página 1 de 3" in pantalla.etiqueta_paginacion.text()

    pantalla.boton_siguiente_pagina.click()
    assert catalogo.llamadas_paginadas[-1] == ("", True, 2, 20)
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-021"

    pantalla.combo_tamano_pagina.setCurrentText("10")
    assert catalogo.llamadas_paginadas[-1] == ("", True, 1, 10)
    assert pantalla.total_paginas == 6

    pantalla.campo_filtro.setText("ART-051")
    pantalla.campo_filtro.returnPressed.emit()
    assert catalogo.llamadas_paginadas[-1] == ("ART-051", True, 1, 10)
    assert pantalla.total_productos == 1
    assert pantalla.tabla_productos.rowCount() == 1
    assert catalogo.llamadas_completas == 0


def test_servicio_catalogo_sql_limit_offset() -> None:
    """Verifica que ServicioCatalogo.consultar_productos_paginado genere SQL con COUNT, LIMIT y OFFSET."""
    sentencias_sql: list[str] = []

    class _ResultadoScalars:
        def __init__(self, filas: list[object]) -> None:
            self._filas = filas

        def all(self) -> list[object]:
            return self._filas

    class _SesionFake:
        def scalar(self, consulta: object) -> int:
            sentencias_sql.append(str(consulta))
            return 55

        def scalars(self, consulta: object) -> _ResultadoScalars:
            sentencias_sql.append(str(consulta))
            return _ResultadoScalars([])

    class _PersistenciaFake:
        @contextmanager
        def sesion_lectura(self):  # type: ignore[no-untyped-def]
            yield _SesionFake()

    class _UsuariosFake:
        def exigir_permiso(self, _actor: object, _permiso: object) -> object:
            return SimpleNamespace(rol=RolUsuario.ADMINISTRADOR)

    servicio = ServicioCatalogo(
        persistencia=_PersistenciaFake(),  # type: ignore[arg-type]
        gestion_usuarios=_UsuariosFake(),  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        analizador_archivos=None,  # type: ignore[arg-type]
    )

    pagina = servicio.consultar_productos_paginado(
        criterio="REM",
        actor_id=uuid4(),
        incluir_desactivados=False,
        pagina=99,
        tamano_pagina=20,
    )
    assert pagina.total == 55
    assert pagina.pagina == 3
    assert pagina.tamano_pagina == 20
    assert len(sentencias_sql) == 2
    assert "count(" in sentencias_sql[0].lower()
    assert "limit" in sentencias_sql[1].lower()
    assert "offset" in sentencias_sql[1].lower()
