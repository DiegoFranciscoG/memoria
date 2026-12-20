# syntax=docker/dockerfile:1
# Etapa 1: construir la rueda del paquete (sin dependencias en ejecución).
FROM python:3.13.18-slim-trixie AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip wheel --no-cache-dir --no-deps --wheel-dir /dist .

# Etapa 2: imagen final mínima, usuario sin privilegios.
FROM python:3.13.18-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MEMORIA_DB=/data/memoria.db
RUN useradd --system --uid 10001 --create-home memoria \
    && mkdir -p /data /app \
    && chown memoria:memoria /data
COPY --from=build /dist/*.whl /tmp/
RUN pip install --no-cache-dir --no-deps /tmp/*.whl && rm /tmp/*.whl
COPY --chown=memoria:memoria eval /app/eval
COPY --chown=memoria:memoria examples /app/examples
WORKDIR /app
USER memoria
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD memoria estado > /dev/null || exit 1
ENTRYPOINT ["memoria"]
CMD ["mcp"]
