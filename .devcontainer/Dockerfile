FROM mcr.microsoft.com/devcontainers/python:3.12-bookworm

# uv: Python package/project manager
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /uvx /usr/local/bin/

# System libraries needed by PySide6 / Qt 6 (xcb platform plugin, OpenGL via Mesa,
# fonts, D-Bus), QtWebEngine extras, plus Xvfb for headless GUI tests (pytest-qt).
RUN apt-get update && export DEBIAN_FRONTEND=noninteractive \
    && apt-get install -y --no-install-recommends \
        # OpenGL / EGL (software rendering via Mesa)
        libgl1 libegl1 libgl1-mesa-dri libglib2.0-0 \
        # X11 / xcb platform plugin
        libx11-xcb1 libxkbcommon0 libxkbcommon-x11-0 \
        libxcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
        libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-shm0 \
        libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 \
        libxrender1 libxi6 libsm6 libice6 \
        # Wayland platform plugin (in case you switch QT_QPA_PLATFORM)
        libwayland-client0 libwayland-cursor0 libwayland-egl1 \
        # Fonts, D-Bus
        libfontconfig1 libfreetype6 fonts-dejavu-core fonts-noto-color-emoji libdbus-1-3 \
        # QtWebEngine / QtMultimedia extras
        libnss3 libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxshmfence1 \
        libasound2 libgbm1 libdrm2 \
        # Headless display for tests + tiny X clients to sanity-check forwarding
        xvfb xauth x11-apps \
    && apt-get clean && rm -rf /var/lib/apt/lists/*
