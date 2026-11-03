#!/usr/bin/env bash
set -e

# Funcion para esperar a que PostgreSQL este listo usando psycopg (incorporado en Python)
esperar_postgresql() {
    python - <<'EOF'
import os
import sys
import time
import psycopg

url = os.getenv("URL_BD_LOCAL", "").strip()
if not url:
    sys.exit(0)

# Adaptar el esquema SQLAlchemy a conexion directa de psycopg
url_conexion = url.replace("postgresql+psycopg://", "postgresql://")
host_info = url_conexion.split("@")[-1] if "@" in url_conexion else url_conexion

print(f"==> Esperando disponibilidad de PostgreSQL en {host_info}...")
for intento in range(60):
    try:
        with psycopg.connect(url_conexion, connect_timeout=2) as conn:
            print("==> PostgreSQL listo para recibir conexiones.")
            sys.exit(0)
    except Exception:
        time.sleep(1)

print("==> ERROR: Tiempo de espera agotado conectando a PostgreSQL.", file=sys.stderr)
sys.exit(1)
EOF
}

# 1. Esperar a la base de datos
esperar_postgresql

# 2. Inicializar la base de datos y migraciones si esta habilitado
if [ "${AUTO_MIGRAR:-1}" = "1" ]; then
    echo "==> Verificando/aplicando migraciones de base de datos..."
    python main.py --inicializar-bd || true
fi

# 3. Determinar accion segun los argumentos pasados
COMANDO="${1:-app}"

case "$COMANDO" in
    app|gui)
        if [ "${USE_HOST_X11:-0}" = "1" ]; then
            echo "==> Iniciando con servidor X11 del host (DISPLAY=${DISPLAY})..."
            exec python main.py "${@:2}"
        else
            echo "==> Iniciando entorno virtual Xvfb + noVNC para acceso via navegador web..."
            rm -f /tmp/.X99-lock /tmp/.X11-unix/X99

            # Iniciar pantalla virtual
            Xvfb :99 -screen 0 "${RESOLUTION:-1280x800x24}" -ac &
            sleep 1

            # Iniciar gestor de ventanas ligero para soporte de dialogos y ventanas modales
            export DISPLAY=:99
            fluxbox &
            sleep 1

            # Iniciar servidor VNC
            x11vnc -display :99 -forever -shared -nopw -rfbport "${VNC_PORT:-5900}" -quiet &
            sleep 1

            # Iniciar servidor noVNC (HTML5)
            websockify --web /usr/share/novnc "${WEB_PORT:-8080}" "localhost:${VNC_PORT:-5900}" &

            echo "================================================================="
            echo " ==> SISTEMA DE GESTION DE INDUMENTARIA (DOCKER)"
            echo " ==> Interfaz grafica disponible en: http://localhost:${WEB_PORT:-8080}/vnc.html"
            echo "     (o simplemente http://localhost:${WEB_PORT:-8080}/ si hay index.html)"
            echo " ==> Servidor VNC directo en el puerto ${VNC_PORT:-5900}"
            echo "================================================================="

            exec python main.py "${@:2}"
        fi
        ;;

    test|tests|pytest)
        shift || true
        export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"
        echo "==> Ejecutando suite de pruebas automatizadas..."
        exec pytest "$@"
        ;;

    python|main.py)
        shift || true
        exec python main.py "$@"
        ;;

    --*)
        exec python main.py "$@"
        ;;

    *)
        exec "$@"
        ;;
esac
