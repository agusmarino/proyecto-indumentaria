"""Pruebas unitarias para el dialogo de inicio de sesion (DialogoInicioSesion)."""

from datetime import datetime
import os
from unittest.mock import MagicMock
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from logica.usuarios import DatosUsuario, RolUsuario
from ui.autenticacion import DialogoInicioSesion


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    instancia = QApplication.instance()
    if instancia is None:
        instancia = QApplication([])
    return instancia


def test_dialogo_login_sin_administrador(qapp: QApplication) -> None:
    """Verifica que con 0 administradores la pestana de Primer Administrador sea visible y activa."""
    gestion_mock = MagicMock()
    gestion_mock.existe_administrador.return_value = False

    dialogo = DialogoInicioSesion(gestion_mock)

    assert dialogo.pestanas.count() == 2
    assert dialogo.pestanas.tabText(0) == "Ingresar"
    assert dialogo.pestanas.tabText(1) == "Primer Administrador"
    assert dialogo.pestanas.currentIndex() == 1
    assert dialogo.pestanas.tabBar().isHidden() is False


def test_dialogo_login_con_administrador_oculta_pestana_primer_admin(qapp: QApplication) -> None:
    """Verifica que si ya existe un administrador, la pestana de Primer Administrador desaparece."""
    gestion_mock = MagicMock()
    gestion_mock.existe_administrador.return_value = True

    dialogo = DialogoInicioSesion(gestion_mock)

    assert dialogo.pestanas.count() == 1
    assert dialogo.pestanas.tabText(0) == "Ingresar"
    assert "Primer Administrador" not in [
        dialogo.pestanas.tabText(i) for i in range(dialogo.pestanas.count())
    ]
    assert dialogo.pestanas.currentIndex() == 0
    assert dialogo.pestanas.tabBar().isHidden() is True


def test_registro_primer_administrador_remueve_pestana(qapp: QApplication) -> None:
    """Verifica que al registrar exitosamente el primer administrador la pestana desaparece de inmediato."""
    admin_mock = DatosUsuario(
        id=uuid.uuid4(),
        identificador="admin",
        nombre="Administrador General",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(),
    )
    gestion_mock = MagicMock()
    # Inicialmente no existe administrador
    gestion_mock.existe_administrador.return_value = False
    gestion_mock.crear_usuario.return_value = admin_mock

    dialogo = DialogoInicioSesion(gestion_mock)
    assert dialogo.pestanas.count() == 2

    # Al crearse el usuario, existe_administrador ahora respondera True
    gestion_mock.existe_administrador.return_value = True
    dialogo.campo_admin_identificador.setText("admin")
    dialogo.campo_admin_nombre.setText("Administrador General")
    dialogo.campo_admin_clave.setText("ClaveSegura123!")

    creado = dialogo.registrar_primer_administrador()

    assert creado == admin_mock
    assert dialogo.pestanas.count() == 1
    assert dialogo.pestanas.tabText(0) == "Ingresar"
    assert "Primer Administrador" not in [
        dialogo.pestanas.tabText(i) for i in range(dialogo.pestanas.count())
    ]
    assert dialogo.pestanas.tabBar().isHidden() is True
