"""Colas de trabajos.

- ColaLocal: hilos dentro del proceso de la API (un equipo, sin dependencias).
- ColaRedis: lista en Redis consumida por N workers (escala horizontal: `--scale worker=N`).
  Entrega confiable: BLMOVE a una lista "en proceso" por worker; si el worker muere,
  al reiniciar devuelve sus trabajos huérfanos a la cola.
"""
import logging
import socket
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

log = logging.getLogger("dtgen")


class ColaLocal:
    def __init__(self, procesar: Callable[[str], object] | None = None, hilos: int = 1):
        self.procesar = procesar
        self.ejecutor = ThreadPoolExecutor(max_workers=hilos, thread_name_prefix="dtgen")

    def encolar(self, id_trabajo: str) -> None:
        if self.procesar is None:
            raise RuntimeError("ColaLocal sin procesador configurado")
        self.ejecutor.submit(self.procesar, id_trabajo)

    def cerrar(self) -> None:
        self.ejecutor.shutdown(wait=False, cancel_futures=True)


class ColaRedis:
    PENDIENTES = "dtgen:cola"

    def __init__(self, url: str):
        import redis  # import diferido: solo se requiere si se usa esta cola
        self.redis = redis.Redis.from_url(url, decode_responses=True)

    def encolar(self, id_trabajo: str) -> None:
        self.redis.lpush(self.PENDIENTES, id_trabajo)

    def pendientes(self) -> int:
        return int(self.redis.llen(self.PENDIENTES))

    def consumir(self, procesar: Callable[[str], object], detener: Callable[[], bool] = lambda: False,
                 nombre: str | None = None) -> None:
        en_proceso = f"dtgen:procesando:{nombre or socket.gethostname()}"
        while (huerfano := self.redis.lmove(en_proceso, self.PENDIENTES, "RIGHT", "LEFT")) is not None:
            log.warning("Reencolando trabajo huérfano %s", huerfano)
        log.info("Worker escuchando %s", self.PENDIENTES)
        while not detener():
            id_trabajo = self.redis.blmove(self.PENDIENTES, en_proceso, 5, "RIGHT", "LEFT")
            if id_trabajo is None:
                continue
            try:
                procesar(id_trabajo)
            finally:
                self.redis.lrem(en_proceso, 1, id_trabajo)
