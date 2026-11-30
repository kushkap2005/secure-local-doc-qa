# Secure Local Document Q&A Engine - application image.
# Build:  docker compose build        Run:  docker compose up

# 1. Start from a small official Python (same version as the development venv).
FROM python:3.12-slim

# 2. System programs the app calls: Tesseract does the OCR (page_reader.py).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
 && rm -rf /var/lib/apt/lists/*

# 3. Settings that apply to every later step and to the running container.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf-cache

WORKDIR /app

# 4. torch first, from PyTorch's CPU-only index (small, no GPU libraries).
#    requirements.txt pins "torch==2.13.0+cpu", a name that only exists for some
#    platforms, so it is installed here and left out of the next step.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.13.0

# 5. All the other libraries. requirements.txt is copied alone first, so Docker
#    re-runs this slow step only when the library list changes, not on code edits.
COPY requirements.txt .
RUN grep -v -e '^torch==' -e '^ragas==' requirements.txt > /tmp/requirements.docker.txt \
 && pip install --default-timeout=100 --retries 5 -r /tmp/requirements.docker.txt

# 6. Download the two small models NOW, while the build has internet. The app
#    itself runs fully offline (vector_store.py sets HF_HUB_OFFLINE=1).
RUN HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 python -c "\
from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2'); \
CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2'); \
print('models cached')"

# 7. Run as a normal user, not root. It owns the data folder and the model cache.
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /app/data \
 && chown -R app:app /app/data /opt/hf-cache

# 8. The application itself (changes most often, so it comes last).
COPY src ./src
COPY frontend ./frontend
COPY --chown=app:app eval ./eval

USER app
EXPOSE 8000

# 9. Docker marks the container "healthy" once the web page answers.
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=4)" || exit 1

# 10. Start the server. 0.0.0.0 = listen on all addresses INSIDE the container
#     (the compose file decides who can reach it from outside).
CMD ["uvicorn", "api:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]