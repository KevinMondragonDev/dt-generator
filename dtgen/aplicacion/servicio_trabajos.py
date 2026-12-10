"""Casos de uso de trabajos: solicitar, procesar, consultar y descargar generaciones de DT."""
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import PurePath

from dtgen.dominio.modelos import DisenoTecnico, EstadoTrabajo, Trabajo

from .generar_dt import GenerarDisenoTecnico
from .puertos import ColaTrabajos, Exportador, LectorDocumentos, RepositorioTrabajos
from .salida_estructurada import ErrorSalidaLLM

log = logging.getLogger("dtgen")

ARCHIVO_ENTRADA = "entrada"
ARCHIVO_JSON = "dt.json"
ARCHIVO_AUDITORIA = "llamadas.jsonl"  # prompts y respuestas crudas de cada intento (seguimiento)


class ErrorValidacion(ValueError):
    pass


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def id_valido(id_trabajo: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{32}", id_trabajo or ""))  # evita path traversal


class AlmacenDT:
    """Persistencia del DT y sus exportaciones; mantiene el resumen del trabajo sincronizado."""

    def __init__(self, repo: RepositorioTrabajos, exportadores: list[Exportador]):
        self.repo = repo
        self.exportadores = {e.extension: e for e in exportadores}

    def cargar(self, id_trabajo: str) -> DisenoTecnico | None:
        datos = self.repo.leer_archivo(id_trabajo, ARCHIVO_JSON) if id_valido(id_trabajo) else None
        return DisenoTecnico.desde_dict(json.loads(datos)) if datos else None

    def guardar(self, t: Trabajo, dt: DisenoTecnico) -> None:
        if dt.version > 1:  # conserva la versión anterior para auditoría
            previo = self.repo.leer_archivo(t.id, ARCHIVO_JSON)
            if previo:
                self.repo.guardar_archivo(t.id, f"dt.v{dt.version - 1}.json", previo)
        self.repo.guardar_archivo(t.id, ARCHIVO_JSON,
                                  json.dumps(dt.a_dict(), ensure_ascii=False, indent=2).encode("utf-8"))
        for ext, exp in self.exportadores.items():
            if not getattr(exp, "bajo_demanda", False):  # docx/pptx se generan al descargar (más costosos)
                self.repo.guardar_archivo(t.id, f"dt.{ext}", exp.exportar(dt))
        t.estado_dt, t.version, t.confianza = dt.estado, dt.version, dt.confianza
        t.alertas_abiertas = sum(1 for a in dt.alertas if not a.resuelta)
        t.actualizado = ahora()
        self.repo.guardar(t)

    def descargar(self, id_trabajo: str, formato: str) -> tuple[bytes, str] | None:
        if not id_valido(id_trabajo):
            return None
        if formato == "json":
            datos = self.repo.leer_archivo(id_trabajo, ARCHIVO_JSON)
            return (datos, "application/json") if datos else None
        if formato == "jsonl":
            datos = self.repo.leer_archivo(id_trabajo, ARCHIVO_AUDITORIA)
            return (datos, "application/x-ndjson") if datos else None
        exp = self.exportadores.get(formato)
        if not exp:
            return None
        if getattr(exp, "bajo_demanda", False):
            dt = self.cargar(id_trabajo)
            return (exp.exportar(dt), exp.tipo_mime) if dt else None
        datos = self.repo.leer_archivo(id_trabajo, f"dt.{formato}")
        return (datos, exp.tipo_mime) if datos else None


class ServicioTrabajos:
    def __init__(self, repo: RepositorioTrabajos, lector: LectorDocumentos, generador: GenerarDisenoTecnico,
                 almacen: AlmacenDT, cola: ColaTrabajos | None = None, max_bytes: int = 10 * 1024 * 1024):
        self.repo, self.lector, self.generador, self.almacen = repo, lector, generador, almacen
        self.cola = cola
        self.max_bytes = max_bytes

    def solicitar(self, nombre_archivo: str, contenido: bytes, nombre: str | None = None) -> Trabajo:
        """Valida la entrada, registra el trabajo y lo encola."""
        ext = PurePath(nombre_archivo or "").suffix.lower()
        if ext not in self.lector.extensiones:
            raise ErrorValidacion(f"Extensión no permitida '{ext}'. Permitidas: {', '.join(self.lector.extensiones)}")
        if not contenido:
            raise ErrorValidacion("El archivo está vacío")
        if len(contenido) > self.max_bytes:
            raise ErrorValidacion(f"El archivo supera {self.max_bytes // (1024 * 1024)} MB")
        try:
            texto = self.lector.leer(nombre_archivo, contenido)  # falla temprano si no se puede leer
        except Exception:
            raise ErrorValidacion("No se pudo leer el documento")
        if len(texto.strip()) < 40:
            raise ErrorValidacion("El documento no tiene texto suficiente (¿es un PDF escaneado?)")
        nombre = (nombre or _titulo(texto) or PurePath(nombre_archivo).stem).strip()[:120]
        t = Trabajo(id=uuid.uuid4().hex, nombre=nombre, archivo=f"{ARCHIVO_ENTRADA}{ext}",
                    creado=ahora(), actualizado=ahora())
        self.repo.guardar_archivo(t.id, t.archivo, contenido)
        self.repo.guardar(t)
        if self.cola:
            self.cola.encolar(t.id)
        return t

    def reintentar(self, id_trabajo: str) -> Trabajo:
        t = self._requerir(id_trabajo)
        if t.estado != EstadoTrabajo.ERROR.value:
            raise ErrorValidacion("Solo se reintentan trabajos con error")
        t.estado, t.error, t.paso, t.actualizado = EstadoTrabajo.PENDIENTE.value, "", "", ahora()
        self.repo.guardar(t)
        if self.cola:
            self.cola.encolar(t.id)
        return t

    def procesar(self, id_trabajo: str) -> Trabajo:
        t = self._requerir(id_trabajo)
        if t.estado == EstadoTrabajo.COMPLETADO.value:
            return t  # idempotente: un mensaje duplicado en la cola no regenera

        def progreso(paso: str):
            t.paso, t.actualizado = paso, ahora()
            self.repo.guardar(t)
            log.info("trabajo=%s paso=%s", id_trabajo[:8], paso)

        t.estado = EstadoTrabajo.PROCESANDO.value
        progreso("Iniciando")
        inicio = time.time()
        try:
            texto = self.lector.leer(t.archivo, self.repo.leer_archivo(t.id, t.archivo) or b"")
            ejecucion = self.generador.ejecutar_con_auditoria(t.nombre, texto, progreso)
            dt = ejecucion.dt
            dt.historial.append({"version": 1, "fecha": ahora(), "autor": "IA",
                                 "accion": f"Generado automáticamente (confianza {dt.confianza}/100)"})
            self.repo.guardar_archivo(t.id, ARCHIVO_AUDITORIA, "\n".join(
                json.dumps(x, ensure_ascii=False) for x in ejecucion.auditoria).encode("utf-8"))
            t.estado = EstadoTrabajo.COMPLETADO.value
            t.duracion_s = round(time.time() - inicio, 1)
            t.llamadas_llm = len(dt.traza_llm)
            t.reintentos_llm = sum(x["intentos"] - 1 for x in dt.traza_llm)
            t.paso = f"Completado · confianza {dt.confianza}/100 · {len(dt.alertas)} alerta(s)"
            self.almacen.guardar(t, dt)
            log.info("trabajo=%s completado segundos=%s confianza=%s", id_trabajo[:8], t.duracion_s, dt.confianza)
            return t
        except Exception as e:  # el trabajo queda en error; el servicio sigue vivo
            log.exception("Fallo generando DT %s", id_trabajo)
            t.estado, t.error = EstadoTrabajo.ERROR.value, _mensaje_publico(e)
            t.duracion_s = round(time.time() - inicio, 1)
            t.actualizado = ahora()
            self.repo.guardar(t)
            return t

    def obtener(self, id_trabajo: str) -> Trabajo | None:
        return self.repo.obtener(id_trabajo) if id_valido(id_trabajo) else None

    def listar(self) -> list[Trabajo]:
        return sorted(self.repo.listar(), key=lambda t: t.creado, reverse=True)

    def descargar(self, id_trabajo: str, formato: str) -> tuple[bytes, str] | None:
        return self.almacen.descargar(id_trabajo, formato)

    def resultado(self, id_trabajo: str, formato: str) -> bytes | None:
        r = self.descargar(id_trabajo, formato)
        return r[0] if r else None

    def _requerir(self, id_trabajo: str) -> Trabajo:
        t = self.obtener(id_trabajo)
        if not t:
            raise KeyError(id_trabajo)
        return t


def _mensaje_publico(e: Exception) -> str:
    """Solo errores de negocio llegan al usuario; los internos no exponen rutas ni detalles."""
    if isinstance(e, (ValueError, ErrorSalidaLLM)):
        return str(e)[:500]
    return f"Error interno ({type(e).__name__}). Revise los registros del servidor."


def _titulo(texto: str) -> str:
    for linea in texto.splitlines():
        if linea.strip():
            return linea.lstrip("# ").split(":")[-1].strip()
    return ""
