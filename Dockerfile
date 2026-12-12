# Surebets en la nube: el mismo servidor que corre en la PC de Jeremy, con las casas reales.
FROM python:3.14-slim

# fuentes para las tarjetas de Discord y la hora de Perú (horas.py y los mensajes usan la hora local)
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-dejavu-core tzdata \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pillow

ENV TZ=America/Lima \
    PYTHONUNBUFFERED=1 \
    SUREBETS_HOST=0.0.0.0 \
    SUREBETS_PUERTO=8790 \
    SUREBETS_DATOS=/datos \
    SUREBETS_DETRAS_PROXY=1

WORKDIR /app
COPY servidor/ servidor/
COPY app/ app/
COPY nube/ nube/

# no correr como root
RUN useradd --create-home surebets && mkdir -p /datos && chown surebets /datos
USER surebets

EXPOSE 8790
VOLUME ["/datos"]
CMD ["sh", "nube/arrancar.sh"]
