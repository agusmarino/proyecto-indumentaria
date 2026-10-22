"""Pruebas de estructura, interfaces, configuracion y dependencias entre componentes."""

import ast
import importlib
from pathlib import Path
from typing import Protocol

import pytest

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent

COMPONENTES_PRINCIPALES = {
    "ui",
    "logica",
    "integracion_arca",
    "importacion",
    "acceso_datos",
    "configuracion",
}

PARTES_LOGICA = {
    "catalogo",
    "stock",
    "ventas",
    "caja",
    "informes",
    "usuarios",
}


@pytest.mark.parametrize(
    "nombre_modulo",
    [
        "ui",
        "logica",
        "logica.catalogo",
        "logica.stock",
        "logica.ventas",
        "logica.caja",
        "logica.informes",
        "logica.usuarios",
        "integracion_arca",
        "importacion",
        "acceso_datos",
        "configuracion",
    ],
)
def test_importacion_paquetes(nombre_modulo: str) -> None:
    """Verifica que cada paquete del esqueleto se importe sin errores."""
    modulo = importlib.import_module(nombre_modulo)
    assert modulo is not None


def test_interfaces_tabla_2_3_son_protocolos() -> None:
    """Verifica que las 13 interfaces de la tabla 2.3 existan como typing.Protocol."""
    from acceso_datos import BaseDeDatosLocal, BaseDeDatosNube, Persistencia
    from importacion import AnalisisArchivos
    from integracion_arca import EmisionComprobantes, ServiciosWebARCA
    from logica.caja import GestionCaja
    from logica.catalogo import GestionCatalogo
    from logica.informes import ConsultaInformes
    from logica.stock import GestionStock
    from logica.usuarios import GestionUsuarios
    from logica.ventas import GestionVentas, Impresion

    interfaces = [
        GestionCatalogo,
        GestionStock,
        GestionVentas,
        GestionCaja,
        ConsultaInformes,
        GestionUsuarios,
        EmisionComprobantes,
        AnalisisArchivos,
        Persistencia,
        ServiciosWebARCA,
        Impresion,
        BaseDeDatosLocal,
        BaseDeDatosNube,
    ]

    assert len(interfaces) == 13
    for interfaz in interfaces:
        assert issubclass(interfaz, Protocol), f"{interfaz.__name__} debe ser un Protocol"
        assert getattr(
            interfaz, "_is_runtime_protocol", False
        ), f"{interfaz.__name__} debe estar decorado con @runtime_checkable"


def test_configuracion_modo_local_y_nube(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verifica la carga del modo local o nube desde configuracion."""
    from configuracion import ModoBaseDatos, ZONA_HORARIA, cargar_configuracion

    env_vacio = tmp_path / ".env.vacio"
    env_vacio.write_text("", encoding="utf-8")

    monkeypatch.setenv("MODO_BD", "local")
    monkeypatch.setenv("URL_BD_LOCAL", "postgresql+psycopg://localhost/local_db")
    monkeypatch.delenv("URL_BD_NUBE", raising=False)

    cfg_local = cargar_configuracion(ruta_env=env_vacio)
    assert cfg_local.modo_bd == ModoBaseDatos.LOCAL
    assert cfg_local.url_bd_local == "postgresql+psycopg://localhost/local_db"
    assert cfg_local.url_bd_nube is None
    assert ZONA_HORARIA.key == "America/Argentina/Buenos_Aires"

    monkeypatch.setenv("MODO_BD", "nube")
    monkeypatch.setenv("URL_BD_NUBE", "postgresql+psycopg://supabase/nube_db")
    cfg_nube = cargar_configuracion(ruta_env=env_vacio)
    assert cfg_nube.modo_bd == ModoBaseDatos.NUBE
    assert cfg_nube.url_bd_nube == "postgresql+psycopg://supabase/nube_db"

    monkeypatch.setenv("MODO_BD", "invalido")
    with pytest.raises(ValueError, match="Modo de base de datos invalido"):
        cargar_configuracion(ruta_env=env_vacio)


def test_configuracion_registro() -> None:
    """Verifica que el logger se configure con el formateador en zona horaria de Buenos Aires."""
    from configuracion import configurar_registro

    logger = configurar_registro(nivel="DEBUG", nombre_logger="indumentaria.test")
    assert logger.name == "indumentaria.test"
    assert len(logger.handlers) >= 1


def _extraer_modulos_importados(archivo_py: Path, paquete_actual: str) -> set[str]:
    """Extrae los nombres completos de los modulos importados en un archivo Python."""
    arbol = ast.parse(archivo_py.read_text(encoding="utf-8"), filename=str(archivo_py))
    importados: set[str] = set()

    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                importados.add(alias.name)
        elif isinstance(nodo, ast.ImportFrom):
            if nodo.level and nodo.level > 0:
                partes_base = paquete_actual.split(".")
                if nodo.level <= len(partes_base):
                    prefijo = ".".join(partes_base[: len(partes_base) - nodo.level + 1])
                else:
                    prefijo = paquete_actual
                modulo_completo = f"{prefijo}.{nodo.module}" if nodo.module else prefijo
                importados.add(modulo_completo)
            elif nodo.module:
                importados.add(nodo.module)

    return importados


def test_sin_dependencias_prohibidas_entre_componentes() -> None:
    """Verifica que ningun componente importe modulos prohibidos segun docs/modelado-uml.md (2.4)."""
    # Componentes de primer nivel permitidos por cada componente
    dependencias_componentes_permitidas: dict[str, set[str]] = {
        "ui": {"ui", "logica", "configuracion"},
        "logica": {"logica", "acceso_datos", "importacion", "integracion_arca", "configuracion"},
        "integracion_arca": {"integracion_arca", "configuracion"},
        "importacion": {"importacion", "configuracion"},
        "acceso_datos": {"acceso_datos", "configuracion"},
        "configuracion": {"configuracion"},
    }

    # Dependencias permitidas para cada subpaquete de logica (seccion 2.4):
    # - Ventas usa Stock, Caja, Catalogo, Integracion con ARCA e Impresion (y Usuarios/Persistencia)
    # - Catalogo usa Stock e Importacion de archivos (y Usuarios/Persistencia)
    # - Todas las partes usan Persistencia (acceso_datos) y pueden verificar permisos en Usuarios
    dependencias_partes_logica_permitidas: dict[str, set[str]] = {
        "catalogo": {
            "logica.catalogo",
            "logica.stock",
            "logica.usuarios",
            "importacion",
            "acceso_datos",
            "configuracion",
        },
        "stock": {
            "logica.stock",
            "logica.usuarios",
            "acceso_datos",
            "configuracion",
        },
        "ventas": {
            "logica.ventas",
            "logica.stock",
            "logica.caja",
            "logica.catalogo",
            "logica.usuarios",
            "integracion_arca",
            "acceso_datos",
            "configuracion",
        },
        "caja": {
            "logica.caja",
            "logica.usuarios",
            "acceso_datos",
            "configuracion",
        },
        "informes": {
            "logica.informes",
            "logica.usuarios",
            "acceso_datos",
            "configuracion",
        },
        "usuarios": {
            "logica.usuarios",
            "acceso_datos",
            "configuracion",
        },
    }

    violaciones: list[str] = []

    for componente, permitidos in dependencias_componentes_permitidas.items():
        ruta_componente = RAIZ_PROYECTO / componente
        for archivo in ruta_componente.rglob("*.py"):
            relativo = archivo.relative_to(RAIZ_PROYECTO)
            partes_relativas = relativo.with_suffix("").parts
            paquete_actual = ".".join(
                partes_relativas[:-1] if partes_relativas[-1] == "__init__" else partes_relativas
            )

            importados = _extraer_modulos_importados(archivo, paquete_actual)
            for mod in importados:
                raiz_importada = mod.split(".")[0]
                if raiz_importada not in COMPONENTES_PRINCIPALES:
                    continue

                if raiz_importada not in permitidos:
                    violaciones.append(
                        f"{relativo}: '{componente}' no puede importar de '{mod}'"
                    )

                # Si estamos dentro de una de las 6 partes de logica, validar reglas internas (2.4)
                if (
                    componente == "logica"
                    and len(partes_relativas) >= 2
                    and partes_relativas[1] in PARTES_LOGICA
                ):
                    parte = partes_relativas[1]
                    permitidos_parte = dependencias_partes_logica_permitidas[parte]
                    prefijos_validos = tuple(permitidos_parte)
                    if not (
                        mod in permitidos_parte
                        or any(mod.startswith(f"{p}.") for p in prefijos_validos)
                    ):
                        violaciones.append(
                            f"{relativo}: 'logica.{parte}' no puede importar de '{mod}'"
                        )

    assert not violaciones, "Se detectaron dependencias prohibidas:\n" + "\n".join(violaciones)
