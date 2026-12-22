# faster-whisper on an AMD GPU (ROCm) for dictation; `./install.sh --gpu` builds it. The daemon mounts
# worker.py and the models into it, so there is nothing of dyktafon's inside.
FROM docker.io/rocm/dev-ubuntu-24.04:7.2.2-complete

RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# WHY: the CTranslate2 release zip nests the wheels in a folder and names them manylinux_*.
RUN set -eux \
    && curl -fsSL -o /tmp/ct2.zip \
        https://github.com/OpenNMT/CTranslate2/releases/download/v4.7.1/rocm-python-wheels-Linux.zip \
    && unzip -q /tmp/ct2.zip -d /tmp/ct2 \
    && pip install --break-system-packages --no-cache-dir \
        "$(find /tmp/ct2 -maxdepth 3 -name 'ctranslate2-*-cp312-cp312-*x86_64*.whl' | head -n1)" faster-whisper==1.2.1 \
    && rm -rf /tmp/ct2 /tmp/ct2.zip \
    && python3 -c "import faster_whisper, ctranslate2; print(ctranslate2.__version__)"
