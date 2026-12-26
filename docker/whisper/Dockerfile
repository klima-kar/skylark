FROM docker.io/rocm/dev-ubuntu-24.04:7.2.4-complete

ARG CTRANSLATE2=4.7.1
ARG FASTER_WHISPER=1.2.1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl python3 python3-pip unzip \
    && rm -rf /var/lib/apt/lists/*

RUN set -eux \
    && releases=https://github.com/OpenNMT/CTranslate2/releases/download \
    && curl -fsSL -o /tmp/wheels.zip "$releases/v$CTRANSLATE2/rocm-python-wheels-Linux.zip" \
    && unzip -q /tmp/wheels.zip -d /tmp/wheels \
    && wheel=$(find /tmp/wheels -maxdepth 3 -name 'ctranslate2-*-cp312-cp312-*x86_64*.whl' | head -n1) \
    && pip install --break-system-packages --no-cache-dir "$wheel" "faster-whisper==$FASTER_WHISPER" \
    && rm -rf /tmp/wheels /tmp/wheels.zip \
    && python3 -c "import faster_whisper, ctranslate2; print(ctranslate2.__version__)"
