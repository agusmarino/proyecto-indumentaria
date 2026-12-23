"""Pruebas unitarias de interfaz para PantallaAjustarStock."""

from datetime import datetime
import os
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication, QSizePolicy

from configuracion import ZONA_HORARIA
from logica.usuarios import DatosUsuario, RolUsuario
from ui.contexto import ContextoServiciosUI
from ui.estilos import aplicar_tema_aplicacion
from ui.pantalla_ajustar_stock import PantallaAjustarStock


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Instancia de QApplication en modo offscreen para pruebas de UI."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instancia = QApplication.instance()
    if instancia is None:
        instancia = QApplication([])
    return instancia


class _DobleStock:
    def obtener_stock_actual(self, codigo: str, *, actor_id: object) -> int:
        _ = (codigo, actor_id)
        return 1


class _DobleCatalogo:
    def obtener_producto(self, codigo: str, *, actor_id: object) -> object:
        _ = actor_id
        from types import SimpleNamespace

        return SimpleNamespace(
            codigo=codigo,
            nombre="Remera Manga Larga Estampada",
            talle="XL",
        )


def test_badge_disponibilidad_expande_y_lote_es_desplegable(
    qapp: QApplication,
) -> None:
    """Verifica que el badge de stock no se corte y que el lote inicie plegado."""
    aplicar_tema_aplicacion(qapp)
    usuario = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Admin",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )
    contexto = ContextoServiciosUI(
        gestion_usuarios=None,  # type: ignore[arg-type]
        gestion_catalogo=_DobleCatalogo(),  # type: ignore[arg-type]
        gestion_stock=_DobleStock(),  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=None,  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
    )

    pantalla = PantallaAjustarStock(contexto, usuario)
    pantalla.resize(1024, 560)
    pantalla.show()
    qapp.processEvents()

    # El badge de disponibilidad debe expandirse horizontalmente al ancho del formulario
    assert (
        pantalla.etiqueta_detalle_producto.sizePolicy().horizontalPolicy()
        == QSizePolicy.Policy.Expanding
    )
    pantalla.campo_codigo.setText("TAQ6804%3K00")
    assert pantalla.buscar_stock_producto() == 1
    qapp.processEvents()
    assert pantalla.etiqueta_detalle_producto.width() >= (
        pantalla.campo_cantidad_nueva.width() - 4
    )
    altura_necesaria = pantalla.etiqueta_detalle_producto.heightForWidth(
        pantalla.etiqueta_detalle_producto.width()
    )
    assert pantalla.etiqueta_detalle_producto.height() >= altura_necesaria

    # Tambien verificar que si el texto envuelve en multiples lineas no se recorta
    pantalla.etiqueta_detalle_producto.setText(
        "Stock actual de 'TAQ6804%3K00' "
        "(Remera Manga Larga Estampada Edicion Especial Temporada Invierno - Talle XXL): 1 unidad(es)"
    )
    pantalla.resize(640, 560)
    qapp.processEvents()
    altura_multilinea = pantalla.etiqueta_detalle_producto.heightForWidth(
        pantalla.etiqueta_detalle_producto.width()
    )
    assert pantalla.etiqueta_detalle_producto.height() >= altura_multilinea
    pantalla.resize(1024, 560)
    qapp.processEvents()

    # La seccion de carga por lote inicia plegada para mostrar la confirmacion debajo
    assert pantalla.boton_toggle_lote.isChecked() is False
    assert pantalla.panel_lote.isHidden() is True
    assert pantalla.boton_toggle_lote.text().startswith("▶")
    # La etiqueta de estado entra en la altura de una ventana 1366x768 sin scrollear
    assert (
        pantalla.etiqueta_estado.geometry().bottom() <= pantalla.height()
    )

    # Al desplegar se muestra el contenido del lote
    pantalla.boton_toggle_lote.click()
    qapp.processEvents()
    assert pantalla.boton_toggle_lote.isChecked() is True
    assert pantalla.panel_lote.isHidden() is False
    assert pantalla.boton_toggle_lote.text().startswith("▼")

    # Al volver a hacer clic se pliega nuevamente
    pantalla.boton_toggle_lote.click()
    qapp.processEvents()
    assert pantalla.panel_lote.isHidden() is True
    pantalla.close()


def test_ajustar_stock_no_recarga_catalogo_completo_y_comparte_cache(
    qapp: QApplication,
) -> None:
    """Verifica que ajustar stock solo invalide el cache sin consultar 32k productos en la UI."""
    from decimal import Decimal
    from types import SimpleNamespace
    from logica.catalogo import DatosProductoCatalogo
    from logica.stock import DatosAjusteStock
    from logica.usuarios import Permiso
    from ui.ventana_principal import VentanaPrincipal

    class _DobleUsuarios:
        def tiene_permiso(self, _usuario: object, _permiso: object) -> bool:
            return True

        def exigir_permiso(self, _actor: object, _permiso: object) -> object:
            return SimpleNamespace(rol=RolUsuario.ADMINISTRADOR)

    class _DobleCatalogoContador:
        def __init__(self) -> None:
            self.consultas_completas = 0
            self.consultas_paginadas = 0
            self.stock_actual = 1

        def _producto(self) -> DatosProductoCatalogo:
            return DatosProductoCatalogo(
                codigo="TAQ6804%3K00",
                nombre="Remera",
                categoria="Remeras",
                talle="M",
                precio_compra=Decimal("100.00"),
                precio_venta=Decimal("1100.00"),
                stock=self.stock_actual,
                activo=True,
                actualizado_en=datetime.now(tz=ZONA_HORARIA),
            )

        def consultar_productos(
            self,
            criterio: str = "",
            *,
            actor_id: object,
            incluir_desactivados: bool = False,
        ) -> list[DatosProductoCatalogo]:
            _ = (actor_id, incluir_desactivados)
            if criterio == "":
                self.consultas_completas += 1
            return [self._producto()]

        def consultar_productos_paginado(
            self,
            criterio: str = "",
            *,
            actor_id: object,
            incluir_desactivados: bool = False,
            pagina: int = 1,
            tamano_pagina: int = 20,
        ) -> object:
            from logica.catalogo import PaginaProductosCatalogo

            _ = (criterio, actor_id, incluir_desactivados)
            self.consultas_paginadas += 1
            return PaginaProductosCatalogo(
                items=(self._producto(),),
                total=1,
                pagina=pagina,
                tamano_pagina=tamano_pagina,
            )

        def obtener_producto(self, codigo: str, *, actor_id: object) -> object:
            _ = actor_id
            return SimpleNamespace(codigo=codigo, nombre="Remera", talle="M")

    class _DobleStockAjuste:
        def __init__(self, cat: _DobleCatalogoContador) -> None:
            self._cat = cat

        def obtener_stock_actual(self, _codigo: str, *, actor_id: object) -> int:
            _ = actor_id
            return self._cat.stock_actual

        def ajustar_stock(
            self,
            *,
            codigo_producto: str,
            cantidad_nueva: int,
            motivo: str,
            actor_id: object,
            es_carga_inicial: bool = False,
        ) -> DatosAjusteStock:
            anterior = self._cat.stock_actual
            self._cat.stock_actual = cantidad_nueva
            return DatosAjusteStock(
                id=uuid4(),
                codigo_producto=codigo_producto,
                cantidad_anterior=anterior,
                cantidad_nueva=cantidad_nueva,
                motivo=motivo,
                es_carga_inicial=es_carga_inicial,
                usuario_id=actor_id,  # type: ignore[arg-type]
                creado_en=datetime.now(tz=ZONA_HORARIA),
                producto_reactivado=False,
            )

    class _DobleCaja:
        def obtener_jornada_abierta(self, *, actor_id: object) -> None:
            _ = actor_id
            return None

    class _DobleVentas:
        def listar_promociones(self, **_kwargs: object) -> list[object]:
            return []

        def iniciar_venta(self, *, actor_id: object) -> object:
            from logica.ventas import ErrorVentas

            _ = actor_id
            raise ErrorVentas("Caja cerrada en prueba")

    usuario = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Admin",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )
    catalogo = _DobleCatalogoContador()
    contexto = ContextoServiciosUI(
        gestion_usuarios=_DobleUsuarios(),  # type: ignore[arg-type]
        gestion_catalogo=catalogo,  # type: ignore[arg-type]
        gestion_stock=_DobleStockAjuste(catalogo),  # type: ignore[arg-type]
        gestion_caja=_DobleCaja(),  # type: ignore[arg-type]
        gestion_ventas=_DobleVentas(),  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
    )

    ventana = VentanaPrincipal(contexto, usuario)
    try:
        # Al iniciar en Consultar Catalogo se usa paginacion SQL (0 consultas completas!)
        assert catalogo.consultas_completas == 0
        assert catalogo.consultas_paginadas == 1
        assert ventana.pantalla_venta._autocompletado_sucio is True
        assert ventana.pantalla_cambio._autocompletado_sucio is True

        # Al ajustar stock no debe dispararse ninguna consulta completa del catalogo
        assert ventana.ir_a_caso_de_uso(Permiso.AJUSTAR_STOCK) is True
        p_stk = ventana.pantalla_ajustar_stock
        p_stk.campo_codigo.setText("TAQ6804%3K00")
        p_stk.campo_cantidad_nueva.setText("5")
        p_stk.campo_motivo.setText("Recuento")
        assert p_stk.confirmar_ajuste_individual() is not None
        assert catalogo.consultas_completas == 0

        # Al ir a Venta se consulta una sola vez y se puebla el completer
        assert ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA) is True
        assert catalogo.consultas_completas == 1
        completer_v = ventana.pantalla_venta.campo_codigo_producto.completer()
        assert completer_v is not None and completer_v.model().rowCount() == 1

        # Al ir a Cambio reutiliza el cache compartido sin re-consultar
        assert ventana.ir_a_caso_de_uso(Permiso.REALIZAR_CAMBIO) is True
        assert catalogo.consultas_completas == 1
        completer_c = ventana.pantalla_cambio.campo_codigo_nuevo.completer()
        assert completer_c is not None and completer_c.model().rowCount() == 1

        # Iniciar nueva venta tampoco dispara una recarga redundante
        ventana.pantalla_venta.iniciar_nueva_venta()
        assert catalogo.consultas_completas == 1

        # Tras un nuevo ajuste de stock se invalida el cache sin bloquear la pantalla actual
        assert ventana.ir_a_caso_de_uso(Permiso.AJUSTAR_STOCK) is True
        p_stk.campo_cantidad_nueva.setText("8")
        assert p_stk.confirmar_ajuste_individual() is not None
        assert catalogo.consultas_completas == 1

        # Al volver a Venta se actualiza una sola vez con el stock actualizado
        assert ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA) is True
        assert catalogo.consultas_completas == 2
        assert "Stock: 8" in str(
            ventana.pantalla_venta._sugerencias_catalogo[0]
        )
    finally:
        ventana.close()
        qapp.processEvents()


def test_motor_postgresql_configura_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifica que el motor PostgreSQL defina connect_timeout y lock_timeout."""
    import acceso_datos.motor as modulo_motor

    capturado: dict[str, object] = {}

    class _MotorFalso:
        def dispose(self) -> None:
            return None

    def _create_engine_falso(url: str, **kwargs: object) -> _MotorFalso:
        capturado["url"] = url
        capturado.update(kwargs)
        return _MotorFalso()

    monkeypatch.setattr(modulo_motor, "create_engine", _create_engine_falso)
    prov = modulo_motor.ProveedorBaseDatosLocal(
        "postgresql+psycopg://postgres:clave@localhost:5432/indumentaria_test"
    )
    prov.cerrar()
    assert capturado["connect_args"] == {
        "connect_timeout": 5,
        "options": "-c lock_timeout=5000",
    }
