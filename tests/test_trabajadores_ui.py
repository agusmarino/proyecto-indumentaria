"""Pruebas unitarias para la ejecucion en segundo plano de tareas de UI (QThreadPool)."""

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from ui.trabajadores import ejecutar_en_segundo_plano


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    instancia = QApplication.instance()
    if instancia is None:
        instancia = QApplication([])
    assert isinstance(instancia, QApplication)
    return instancia


def _esperar_condicion(
    qapp: QApplication,
    predicado: object,
    timeout_s: float = 3.0,
) -> bool:
    limite = time.monotonic() + timeout_s
    while time.monotonic() < limite:
        qapp.processEvents()
        if callable(predicado) and predicado():
            return True
        time.sleep(0.01)
    return False


def test_ejecucion_asincrona_en_hilo_secundario_y_callback_en_hilo_principal(
    qapp: QApplication,
) -> None:
    """Verifica que la tarea corra fuera del hilo principal y restaure los controles al finalizar."""
    contenedor = QWidget()
    boton = QPushButton("Confirmar", contenedor)
    estado = QLabel("", contenedor)

    hilos_observados: dict[str, threading.Thread] = {}
    resultados: list[str] = []

    def _tarea() -> str:
        hilos_observados["tarea"] = threading.current_thread()
        time.sleep(0.05)
        return "ok_arca"

    def _al_exito(valor: str) -> None:
        hilos_observados["callback"] = threading.current_thread()
        resultados.append(valor)

    trabajador = ejecutar_en_segundo_plano(
        _tarea,
        al_exito=_al_exito,
        controles_a_deshabilitar=(boton,),
        mensaje_progreso="Procesando...",
        etiqueta_estado=estado,
        ejecucion_sincrona=False,
    )

    assert trabajador is not None
    assert not boton.isEnabled()
    assert estado.text() == "Procesando..."

    completo = _esperar_condicion(qapp, lambda: len(resultados) == 1)
    assert completo
    assert resultados == ["ok_arca"]
    assert boton.isEnabled()
    assert hilos_observados["tarea"] is not threading.main_thread()
    assert hilos_observados["callback"] is threading.main_thread()


def test_ejecucion_asincrona_maneja_excepcion_y_rehabilita_controles(
    qapp: QApplication,
) -> None:
    """Verifica que un error en segundo plano llegue al callback de error en el hilo principal."""
    contenedor = QWidget()
    boton = QPushButton("Probar", contenedor)
    errores: list[Exception] = []
    hilo_error: list[threading.Thread] = []

    def _tarea_con_falla() -> None:
        raise RuntimeError("Fallo simulado de red")

    def _al_error(exc: Exception) -> None:
        hilo_error.append(threading.current_thread())
        errores.append(exc)

    ejecutar_en_segundo_plano(
        _tarea_con_falla,
        al_exito=lambda _: None,
        al_error=_al_error,
        controles_a_deshabilitar=(boton,),
        ejecucion_sincrona=False,
    )

    completo = _esperar_condicion(qapp, lambda: len(errores) == 1)
    assert completo
    assert isinstance(errores[0], RuntimeError)
    assert "Fallo simulado de red" in str(errores[0])
    assert boton.isEnabled()
    assert hilo_error[0] is threading.main_thread()


def test_ejecucion_sincrona_restaura_estado_previo_de_controles(
    qapp: QApplication,
) -> None:
    """Verifica que los controles previamente deshabilitados permanezcan deshabilitados al terminar."""
    contenedor = QWidget()
    boton_activo = QPushButton("Activo", contenedor)
    boton_inactivo = QPushButton("Inactivo", contenedor)
    boton_inactivo.setEnabled(False)

    salida: list[int] = []
    ejecutar_en_segundo_plano(
        lambda: 42,
        al_exito=salida.append,
        controles_a_deshabilitar=(boton_activo, boton_inactivo),
        ejecucion_sincrona=True,
    )

    assert salida == [42]
    assert boton_activo.isEnabled()
    assert not boton_inactivo.isEnabled()
