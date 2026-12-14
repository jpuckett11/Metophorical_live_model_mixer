# Neuron Mixing Console in a container. For a Linux PC with an NVIDIA card
# how to build & run its in README.md under "Docker"
#
# what is in here: Python, the libraries Qt needs to draw a win, PyTorch w/
# its own copy of CUDA, & the console. No model is baked in. mdls & the
#desk's saved settings live in a volume mounted at /data, so they outlive the
# container
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    QT_QPA_PLATFORM=xcb \
    QT_X11_NO_MITSHM=1 \
    HOME=/data/home \
    HF_HOME=/data/huggingface

# Qt draws thru the X11 libraries; a slim image has none of them
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 libegl1 libglib2.0-0 libdbus-1-3 libfontconfig1 libfreetype6 \
        libx11-xcb1 libxcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
        libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 \
        libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon0 libxkbcommon-x11-0 \
        libxrender1 libxi6 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# PyTorch 1st, from its own index, so its the CUDA build (the same step setup.sh does)
RUN pip install torch --index-url https://download.pytorch.org/whl/cu130 \
    && pip install -r requirements.txt

COPY nmc ./nmc
COPY LICENSE.md NOTICE.md README.md ./

# run as an ordinary user, not root. 1000 is the 1st user on most Linux desktops,
# which is also what lets the container draw on that user's screen
RUN useradd --uid 1000 --no-create-home nmc && mkdir -p /data/home /data/huggingface && chown -R nmc /data
USER nmc
VOLUME /data

ENTRYPOINT ["python", "-m", "nmc"]
