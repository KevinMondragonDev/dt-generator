"""Repositorio de trabajos en disco: <datos>/trabajos/<id>/{trabajo.json, entrada.*, dt.json, dt.md}."""
import json
import os
import time
import threading
from dataclasses import asdict
from pathlib import Path

from dtgen.dominio.modelos import Trabajo


def _reintentar(op, intentos: int = 20, espera: float = 0.02):
    for i in range(intentos):
        try:
            return op()
        except PermissionError:
            if i == intentos - 1:
                raise
            time.sleep(espera)


def _ruta_larga(p: Path) -> Path:
    """En Windows, el prefijo \\\\?\\ evita el límite de 260 caracteres de MAX_PATH."""
    if os.name == "nt" and not str(p).startswith("\\\\?\\"):
        return Path("\\\\?\\" + str(p))
    return p


class RepositorioTrabajosFS:
    def __init__(self, carpeta: str | Path):
        self.base = Path(carpeta) / "trabajos"
        self.base.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _dir(self, id_trabajo: str) -> Path:
        d = (self.base / id_trabajo).resolve()
        if d.parent != self.base.resolve():
            raise ValueError("id de trabajo inválido")
        return _ruta_larga(d)

    def guardar(self, trabajo: Trabajo) -> None:
        self.guardar_archivo(trabajo.id, "trabajo.json",
                             json.dumps(asdict(trabajo), ensure_ascii=False, indent=2).encode("utf-8"))

    def obtener(self, id_trabajo: str) -> Trabajo | None:
        datos = self.leer_archivo(id_trabajo, "trabajo.json")
        return Trabajo(**json.loads(datos)) if datos else None

    def listar(self) -> list[Trabajo]:
        return [t for d in self.base.iterdir() if d.is_dir() and (t := self.obtener(d.name))]

    def guardar_archivo(self, id_trabajo: str, nombre: str, contenido: bytes) -> None:
        destino = self._dir(id_trabajo) / Path(nombre).name
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(destino.suffix + ".tmp")
        with self._lock:  # escritura atómica: el lector nunca ve un archivo a medias
            tmp.write_bytes(contenido)
            _reintentar(lambda: os.replace(tmp, destino))

    def leer_archivo(self, id_trabajo: str, nombre: str) -> bytes | None:
        ruta = self._dir(id_trabajo) / Path(nombre).name
        # En Windows, leer justo mientras otro hilo hace os.replace da PermissionError transitorio
        return _reintentar(lambda: ruta.read_bytes() if ruta.is_file() else None)
