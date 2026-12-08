# API + extraction worker. Debian slim (not Alpine): the opencv and pdfium wheels need glibc.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# OCR engine + language packs (English, German, French). Kept in its own layer.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-deu tesseract-ocr-fra \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py \
    && pip install ".[dev]" \
    && rm -rf app build *.egg-info

# Second OCR engine (PaddleOCR models on ONNX, bundled in the wheel: no download at runtime).
# Installed without its opencv-python dependency, which needs GUI libraries and would shadow the
# headless OpenCV above; its other dependencies are listed explicitly.
RUN pip install --no-deps "rapidocr_onnxruntime==1.4.4" \
    && pip install "onnxruntime>=1.17" "pyclipper>=1.2" "shapely>=2.0.5" six tqdm

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY docker/entrypoint.sh /entrypoint.sh
COPY tests ./tests
RUN pip install --no-deps . && chmod +x /entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
