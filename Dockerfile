# Dockerfile para Sistema de Gestion de Indumentaria
# Incluye Python 3.12, dependencias de PySide6 (Qt6), PostgreSQL client, Xvfb y noVNC para acceso via navegador web.

FROM python:3.12-slim-bookworm

LABEL maintainer="Tienda de Indumentaria" \
      description="Sistema de gestion para tienda minorista de indumentaria con GUI PySide6 y noVNC"

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    DISPLAY=:99 \
    QT_QPA_PLATFORM=xcb

# 1. Instalar dependencias del sistema operativo (Qt6/PySide6, X11, Postgres client, Xvfb, fluxbox, noVNC)
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Utilidades basicas y compilacion
    curl \
    git \
    build-essential \
    libpq-dev \
    postgresql-client \
    # Dependencias de bibliotecas graficas y de fuentes para Qt6 / PySide6
    libgl1 \
    libegl1 \
    libglib2.0-0 \
    libfontconfig1 \
    libdbus-1-3 \
    libxkbcommon0 \
    libxkbcommon-x11-0 \
    libx11-xcb1 \
    libxcb-cursor0 \
    libxcb-icccm4 \
    libxcb-image0 \
    libxcb-keysyms1 \
    libxcb-randr0 \
    libxcb-render-util0 \
    libxcb-shape0 \
    libxcb-sync1 \
    libxcb-xfixes0 \
    libxcb-xinerama0 \
    libxcb-xkb1 \
    libxrender1 \
    libxi6 \
    libsm6 \
    libice6 \
    libnss3 \
    # Servidor X virtual, gestor de ventanas y pasarela Web noVNC
    xvfb \
    x11vnc \
    fluxbox \
    novnc \
    websockify \
    && ln -s /usr/share/novnc/vnc.html /usr/share/novnc/index.html \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 2. Instalar dependencias del proyecto (aprovechando cache de capas de Docker)
COPY pyproject.toml .env.example /app/
RUN pip install --upgrade pip \
    && pip install -e ".[dev]"

# 3. Copiar el codigo fuente completo
COPY . /app/

# Reinstalar en modo editable con el codigo disponible
RUN pip install -e ".[dev]" \
    && chmod +x /app/docker/entrypoint.sh

# Crear directorio de datos de la aplicacion
RUN mkdir -p /root/.local/share/SistemaIndumentaria/logs \
             /root/.local/share/SistemaIndumentaria/certificados

# Puerto 8080: Web UI noVNC (HTML5)
# Puerto 5900: VNC directo
EXPOSE 8080 5900

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["app"]
