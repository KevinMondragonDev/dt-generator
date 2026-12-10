FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DTGEN_DATOS_DIR=/data \
    DTGEN_CONOCIMIENTO_DIR=/app/conocimiento

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY dtgen ./dtgen
COPY conocimiento ./conocimiento
COPY ejemplos ./ejemplos

# Usuario sin privilegios
RUN useradd --uid 10001 --create-home app && mkdir -p /data && chown app:app /data
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/salud', timeout=4)"

CMD ["uvicorn", "dtgen.adaptadores.entrada.api.app:crear_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
