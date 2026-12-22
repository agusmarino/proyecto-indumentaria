"""Utilidades de ejecucion en segundo plano para mantener responsiva la interfaz PySide6."""

from collections.abc import Callable, Sequence
import os
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication, QLabel, QWidget

_TRABAJADORES_ACTIVOS: set[tuple["TrabajadorSegundoPlano[Any]", "_ReceptorUI"]] = set()


def es_entorno_headless() -> bool:
    """Indica si Qt esta corriendo en modo offscreen (p. ej. pruebas automatizadas)."""
    return os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"


class _SenalesTrabajador(QObject):
    """Senales emitidas desde un trabajador en segundo plano."""

    exito = Signal(object)
    error = Signal(object)
    finalizado = Signal()


class _ReceptorUI(QObject):
    """Receptor con afinidad al hilo principal de Qt para ejecutar callbacks en la UI."""

    def __init__(
        self,
        *,
        on_exito: Callable[[object], None],
        on_error: Callable[[object], None],
        on_fin: Callable[[], None],
    ) -> None:
        super().__init__()
        self._on_exito = on_exito
        self._on_error = on_error
        self._on_fin = on_fin

    @Slot(object)
    def manejar_exito(self, resultado: object) -> None:
        self._on_exito(resultado)

    @Slot(object)
    def manejar_error(self, exc: object) -> None:
        self._on_error(exc)

    @Slot()
    def manejar_fin(self) -> None:
        self._on_fin()


class TrabajadorSegundoPlano[T](QRunnable):
    """Ejecuta una tarea bloqueante (red, ARCA, USB) en QThreadPool sin congelar la UI."""

    def __init__(self, tarea: Callable[[], T]) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._tarea = tarea
        self.senales = _SenalesTrabajador()

    def run(self) -> None:
        try:
            resultado = self._tarea()
        except Exception as exc:  # noqa: BLE001
            self.senales.error.emit(exc)
        else:
            self.senales.exito.emit(resultado)
        finally:
            self.senales.finalizado.emit()


def _establecer_estado_controles(
    controles: Sequence[QWidget], habilitado: bool
) -> list[tuple[QWidget, bool]]:
    """Deshabilita o restaura el estado previo de los controles indicados."""
    estados_previos: list[tuple[QWidget, bool]] = []
    for control in controles:
        estados_previos.append((control, control.isEnabled()))
        control.setEnabled(habilitado)
    return estados_previos


def ejecutar_en_segundo_plano[T](
    tarea: Callable[[], T],
    *,
    al_exito: Callable[[T], Any],
    al_error: Callable[[Exception], Any] | None = None,
    controles_a_deshabilitar: Sequence[QWidget] = (),
    mensaje_progreso: str = "",
    etiqueta_estado: QLabel | None = None,
    ejecucion_sincrona: bool | None = None,
    mostrar_espera: bool = True,
) -> TrabajadorSegundoPlano[T] | None:
    """Ejecuta ``tarea`` en QThreadPool (o de forma sincrona si se solicita / en entorno headless).

    Deshabilita los controles indicados y muestra cursor de espera mientras dura la operacion.
    """
    usar_sincrono = (
        es_entorno_headless()
        if ejecucion_sincrona is None
        else ejecucion_sincrona
    )

    estados_previos = _establecer_estado_controles(
        controles_a_deshabilitar, False
    )
    if etiqueta_estado is not None and mensaje_progreso:
        etiqueta_estado.setStyleSheet("")
        etiqueta_estado.setText(mensaje_progreso)
        etiqueta_estado.setVisible(True)

    app = QApplication.instance()
    if mostrar_espera and isinstance(app, QApplication):
        app.setOverrideCursor(Qt.CursorShape.WaitCursor)

    def _restaurar_ui() -> None:
        if mostrar_espera and isinstance(app, QApplication):
            app.restoreOverrideCursor()
        for control, estaba_habilitado in estados_previos:
            control.setEnabled(estaba_habilitado)

    if usar_sincrono:
        try:
            resultado = tarea()
        except Exception as exc:  # noqa: BLE001
            _restaurar_ui()
            if al_error is not None:
                al_error(exc)
            else:
                raise
        else:
            _restaurar_ui()
            al_exito(resultado)
        return None

    trabajador: TrabajadorSegundoPlano[T] = TrabajadorSegundoPlano(tarea)

    def _al_exito(resultado: object) -> None:
        _restaurar_ui()
        al_exito(resultado)  # type: ignore[arg-type]

    def _al_error(exc: object) -> None:
        _restaurar_ui()
        if al_error is not None and isinstance(exc, Exception):
            al_error(exc)

    def _al_finalizar() -> None:
        _TRABAJADORES_ACTIVOS.discard(par)

    receptor = _ReceptorUI(
        on_exito=_al_exito,
        on_error=_al_error,
        on_fin=_al_finalizar,
    )
    par = (trabajador, receptor)
    _TRABAJADORES_ACTIVOS.add(par)

    trabajador.senales.exito.connect(receptor.manejar_exito)
    trabajador.senales.error.connect(receptor.manejar_error)
    trabajador.senales.finalizado.connect(receptor.manejar_fin)

    pool = QThreadPool.globalInstance()
    pool.start(trabajador)
    return trabajador
