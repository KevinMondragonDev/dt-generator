"""Adaptador de entrada: worker que consume la cola Redis y genera DTs.

  python -m dtgen.adaptadores.entrada.worker
Escala con: docker compose up -d --scale worker=3
"""
import logging
import signal

from dtgen.adaptadores.salida.cola import ColaRedis
from dtgen.contenedor import construir
from dtgen.registro import configurar_logs


def main() -> None:
    configurar_logs()
    c = construir()
    if not isinstance(c.cola, ColaRedis):
        raise SystemExit("El worker requiere DTGEN_COLA=redis")
    c.preparar()
    parar = {"si": False}

    def detener(*_):
        logging.getLogger("dtgen").info("Señal recibida: terminando tras el trabajo actual")
        parar["si"] = True

    signal.signal(signal.SIGTERM, detener)
    signal.signal(signal.SIGINT, detener)
    c.cola.consumir(c.trabajos.procesar, detener=lambda: parar["si"])


if __name__ == "__main__":
    main()
