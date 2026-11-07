"""Pruebas unitarias para la paginacion en PantallaConsultarCatalogo."""

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication

from logica.catalogo import DatosProductoCatalogo
from logica.usuarios import DatosUsuario, RolUsuario
from ui.contexto import ContextoServiciosUI
from ui.pantalla_consulta_catalogo import PantallaConsultarCatalogo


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
        actualizado_en=datetime.now(timezone.utc),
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
        creado_en=datetime.now(timezone.utc),
    )


def test_paginacion_al_presionar_mostrar_todos(qapp: QApplication) -> None:
    """Verifica que 'Mostrar todos' pagine los resultados en lugar de mostrar todos juntos."""
    # Creamos 55 productos
    productos_simulados = [_crear_producto_prueba(i) for i in range(1, 56)]

    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = MagicMock()
    contexto.gestion_catalogo.consultar_productos.return_value = productos_simulados

    usuario_admin = _crear_usuario_prueba(RolUsuario.ADMINISTRADOR)
    pantalla = PantallaConsultarCatalogo(contexto, usuario_admin)

    # Estado inicial vacio
    assert len(pantalla.productos_totales) == 0
    assert len(pantalla.productos_mostrados) == 0
    assert pantalla.tabla_productos.rowCount() == 0
    assert not pantalla.boton_anterior_pagina.isEnabled()
    assert not pantalla.boton_siguiente_pagina.isEnabled()

    # Presionar 'Mostrar todos'
    pantalla.boton_limpiar.click()

    # Verificar que trajo los 55 pero la tabla muestra paginado a 20 (tamano por defecto)
    assert len(pantalla.productos_totales) == 55
    assert len(pantalla.productos_mostrados) == 20
    assert pantalla.tabla_productos.rowCount() == 20
    assert pantalla.pagina_actual == 1
    assert pantalla.total_paginas == 3
    assert "Página 1 de 3" in pantalla.etiqueta_paginacion.text()
    assert "55" in pantalla.etiqueta_conteo_total.text()

    # Botones en pagina 1
    assert not pantalla.boton_primera_pagina.isEnabled()
    assert not pantalla.boton_anterior_pagina.isEnabled()
    assert pantalla.boton_siguiente_pagina.isEnabled()
    assert pantalla.boton_ultima_pagina.isEnabled()
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-001"
    assert pantalla.tabla_productos.item(19, 0).text() == "ART-020"

    # Avanzar a pagina 2
    pantalla.boton_siguiente_pagina.click()
    assert pantalla.pagina_actual == 2
    assert len(pantalla.productos_mostrados) == 20
    assert pantalla.tabla_productos.rowCount() == 20
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-021"
    assert pantalla.tabla_productos.item(19, 0).text() == "ART-040"
    assert pantalla.boton_anterior_pagina.isEnabled()
    assert pantalla.boton_siguiente_pagina.isEnabled()
    assert "Página 2 de 3" in pantalla.etiqueta_paginacion.text()

    # Avanzar a pagina 3 (ultima pagina con 15 elementos restantes)
    pantalla.boton_ultima_pagina.click()
    assert pantalla.pagina_actual == 3
    assert len(pantalla.productos_mostrados) == 15
    assert pantalla.tabla_productos.rowCount() == 15
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-041"
    assert pantalla.tabla_productos.item(14, 0).text() == "ART-055"
    assert pantalla.boton_anterior_pagina.isEnabled()
    assert not pantalla.boton_siguiente_pagina.isEnabled()
    assert not pantalla.boton_ultima_pagina.isEnabled()
    assert "Página 3 de 3" in pantalla.etiqueta_paginacion.text()

    # Volver a la primera pagina
    pantalla.boton_primera_pagina.click()
    assert pantalla.pagina_actual == 1
    assert pantalla.tabla_productos.rowCount() == 20
    assert pantalla.tabla_productos.item(0, 0).text() == "ART-001"

    # Retroceder desde pagina 2
    pantalla.ir_a_pagina_siguiente()
    assert pantalla.pagina_actual == 2
    pantalla.boton_anterior_pagina.click()
    assert pantalla.pagina_actual == 1


def test_cambiar_filas_por_pagina(qapp: QApplication) -> None:
    """Verifica que al cambiar el selector 'Filas por pagina' se recalcule la paginacion."""
    productos = [_crear_producto_prueba(i) for i in range(1, 45)]

    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = MagicMock()
    contexto.gestion_catalogo.consultar_productos.return_value = productos

    usuario = _crear_usuario_prueba(RolUsuario.VENDEDOR)
    pantalla = PantallaConsultarCatalogo(contexto, usuario)
    pantalla.limpiar_busqueda()

    assert pantalla.total_paginas == 3  # 44 items con tamano 20 -> 3 paginas (20, 20, 4)
    assert pantalla.tabla_productos.rowCount() == 20

    # Cambiar a 10 por pagina
    pantalla.combo_tamano_pagina.setCurrentText("10")
    assert pantalla.tamano_pagina == 10
    assert pantalla.total_paginas == 5  # ceil(44 / 10) = 5
    assert pantalla.pagina_actual == 1
    assert pantalla.tabla_productos.rowCount() == 10

    # Cambiar a 50 por pagina
    pantalla.combo_tamano_pagina.setCurrentText("50")
    assert pantalla.tamano_pagina == 50
    assert pantalla.total_paginas == 1
    assert pantalla.pagina_actual == 1
    assert pantalla.tabla_productos.rowCount() == 44
    assert not pantalla.boton_siguiente_pagina.isEnabled()


def test_busqueda_especifica_un_solo_resultado(qapp: QApplication) -> None:
    """Verifica que una busqueda con un unico producto mantenga 1 fila y botones inactivos."""
    un_producto = [_crear_producto_prueba(1)]

    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = MagicMock()
    contexto.gestion_catalogo.consultar_productos.return_value = un_producto

    usuario = _crear_usuario_prueba(RolUsuario.ADMINISTRADOR)
    pantalla = PantallaConsultarCatalogo(contexto, usuario)
    pantalla.campo_criterio.setText("ART-001")
    resultados = pantalla.buscar_productos()

    assert len(resultados) == 1
    assert len(pantalla.productos_mostrados) == 1
    assert pantalla.tabla_productos.rowCount() == 1
    assert pantalla.total_paginas == 1
    assert pantalla.pagina_actual == 1
    assert not pantalla.boton_anterior_pagina.isEnabled()
    assert not pantalla.boton_siguiente_pagina.isEnabled()
    assert "Se encontraron 1 producto(s)." in pantalla.etiqueta_estado.text()


def test_busqueda_sin_resultados(qapp: QApplication) -> None:
    """Verifica el comportamiento cuando no hay resultados."""
    contexto = MagicMock(spec=ContextoServiciosUI)
    contexto.gestion_catalogo = MagicMock()
    contexto.gestion_catalogo.consultar_productos.return_value = []

    usuario = _crear_usuario_prueba(RolUsuario.ADMINISTRADOR)
    pantalla = PantallaConsultarCatalogo(contexto, usuario)
    pantalla.campo_criterio.setText("INEXISTENTE")
    resultados = pantalla.buscar_productos()

    assert resultados == []
    assert len(pantalla.productos_mostrados) == 0
    assert pantalla.tabla_productos.rowCount() == 0
    assert pantalla.total_paginas == 1
    assert pantalla.pagina_actual == 1
    assert not pantalla.boton_anterior_pagina.isEnabled()
    assert not pantalla.boton_siguiente_pagina.isEnabled()
    assert "No se encontraron productos" in pantalla.etiqueta_estado.text()
