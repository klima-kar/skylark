# Natural Polish TTS on the AMD GPU: Chatterbox Multilingual (MIT) on gpu-tools' ROCm PyTorch image.
# WHY --no-deps: chatterbox-tts pins torch==2.6.0 (a CUDA wheel); the base image's ROCm torch must stay.
FROM localhost/gpu-tools-mmaudio
RUN python3 -c "import torch, torchaudio, numpy; print(f'torch=={torch.__version__}'); print(f'torchaudio=={torchaudio.__version__}'); print(f'numpy=={numpy.__version__}')" > /tmp/keep.txt \
    && cat /tmp/keep.txt \
    && pip install --no-cache-dir --no-deps chatterbox-tts==0.1.7 \
    && pip install --no-cache-dir -c /tmp/keep.txt librosa==0.11.0 s3tokenizer transformers==5.2.0 diffusers==0.29.0 \
        resemble-perth conformer==0.3.2 "safetensors>=0.5.3" pykakasi==2.3.0 pyloudnorm omegaconf \
    && python3 -c "import torch; assert 'rocm' in torch.__version__, torch.__version__"
ENV HF_HOME=/data/hf PYTHONWARNINGS=ignore
