"""Utilidades de respaldo (pg_dump) y rotacion de copias para PostgreSQL local."""

from datetime import datetime
import logging
import os
from pathlib import Path
import shutil
import subprocess

from sqlalchemy.engine import make_url

from configuracion import ZONA_HORARIA, obtener_directorio_datos_aplicacion

logger = logging.getLogger("indumentaria.acceso_datos.respaldo")

_RUTAS_PG_DUMP_WINDOWS: tuple[Path, ...] = (
    Path(r"C:\Program Files\PostgreSQL\17\bin\pg_dump.exe"),
    Path(r"C:\Program Files\PostgreSQL\16\bin\pg_dump.exe"),
    Path(r"C:\Program Files\PostgreSQL\15\bin\pg_dump.exe"),
    Path(r"C:\Program Files\PostgreSQL\14\bin\pg_dump.exe"),
    Path(r"C:\Program Files\PostgreSQL\13\bin\pg_dump.exe"),
)


def encontrar_pg_dump(ruta_explicita: Path | str | None = None) -> Path:
    """Localiza el ejecutable ``pg_dump`` en ruta explicita, PATH o instalaciones estandar de Windows."""
    if ruta_explicita is not None:
        candidato = Path(ruta_explicita)
        if candidato.is_file():
            return candidato
        raise FileNotFoundError(
            f"No se encontro el ejecutable pg_dump en '{candidato}'."
        )

    en_path = shutil.which("pg_dump")
    if en_path:
        return Path(en_path)

    for ruta_win in _RUTAS_PG_DUMP_WINDOWS:
        if ruta_win.is_file():
            return ruta_win

    raise FileNotFoundError(
        "No se encontro 'pg_dump' en el PATH ni en las rutas estandar de PostgreSQL "
        "(C:\\Program Files\\PostgreSQL\\16\\bin\\pg_dump.exe)."
    )


def listar_respaldos(directorio: Path | None = None) -> list[Path]:
    """Devuelve los archivos de respaldo (.dump) ordenados del mas reciente al mas antiguo."""
    carpeta = (
        directorio
        if directorio is not None
        else obtener_directorio_datos_aplicacion() / "backups"
    )
    if not carpeta.is_dir():
        return []
    archivos = [p for p in carpeta.glob("respaldo_*.dump") if p.is_file()]
    archivos.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return archivos


def crear_respaldo_base_datos(
    url_bd: str,
    *,
    directorio_destino: Path | None = None,
    retener_ultimos: int = 14,
    ruta_pg_dump: Path | str | None = None,
    timeout_segundos: float = 300.0,
) -> Path:
    """Genera un respaldo comprimido (formato custom de pg_dump) de la base PostgreSQL indicada.

    Aplica rotacion conservando los ``retener_ultimos`` respaldos mas recientes de esa base.
    """
    if not url_bd or not url_bd.strip():
        raise ValueError("La URL de base de datos para respaldo no puede estar vacia.")
    if retener_ultimos < 0:
        raise ValueError("El parametro 'retener_ultimos' no puede ser negativo.")

    pg_dump_bin = encontrar_pg_dump(ruta_pg_dump)
    url_obj = make_url(url_bd.strip())
    nombre_bd = url_obj.database
    if not nombre_bd:
        raise ValueError("La URL de base de datos no especifica el nombre de la base.")

    carpeta = (
        directorio_destino
        if directorio_destino is not None
        else obtener_directorio_datos_aplicacion() / "backups"
    )
    carpeta.mkdir(parents=True, exist_ok=True)

    marca_tiempo = datetime.now(tz=ZONA_HORARIA).strftime("%Y%m%d_%H%M%S")
    archivo_salida = carpeta / f"respaldo_{nombre_bd}_{marca_tiempo}.dump"

    comando: list[str] = [
        str(pg_dump_bin),
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        f"--file={archivo_salida}",
        "-d",
        nombre_bd,
    ]
    if url_obj.host:
        comando.extend(["-h", str(url_obj.host)])
    if url_obj.port is not None:
        comando.extend(["-p", str(url_obj.port)])
    if url_obj.username:
        comando.extend(["-U", str(url_obj.username)])

    entorno = os.environ.copy()
    if url_obj.password is not None:
        entorno["PGPASSWORD"] = str(url_obj.password)

    resultado = subprocess.run(
        comando,
        check=False,
        capture_output=True,
        text=True,
        env=entorno,
        timeout=timeout_segundos,
    )
    if resultado.returncode != 0:
        if archivo_salida.exists():
            archivo_salida.unlink(missing_ok=True)
        detalle = (resultado.stderr or resultado.stdout or "").strip()
        raise RuntimeError(
            f"pg_dump fallo con codigo {resultado.returncode}: {detalle}"
        )

    if not archivo_salida.is_file() or archivo_salida.stat().st_size == 0:
        archivo_salida.unlink(missing_ok=True)
        raise RuntimeError(
            f"pg_dump finalizo sin generar un archivo de respaldo valido en '{archivo_salida}'."
        )

    if retener_ultimos > 0:
        existentes = sorted(
            (p for p in carpeta.glob(f"respaldo_{nombre_bd}_*.dump") if p.is_file()),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        for antiguo in existentes[retener_ultimos:]:
            antiguo.unlink(missing_ok=True)
            logger.info("Respaldo antiguo eliminado por rotacion: %s", antiguo.name)

    logger.info(
        "Respaldo de base de datos '%s' generado exitosamente en '%s' (%d bytes).",
        nombre_bd,
        archivo_salida,
        archivo_salida.stat().st_size,
    )
    return archivo_salida
