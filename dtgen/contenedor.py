"""Raíz de composición: el ÚNICO lugar que conoce a la vez puertos y adaptadores."""
import logging
import time
from dataclasses import dataclass

from dtgen.adaptadores.salida.almacen.conocimiento_fs import RepositorioConocimientoFS
from dtgen.adaptadores.salida.almacen.trabajos_fs import RepositorioTrabajosFS
from dtgen.adaptadores.salida.cola import ColaLocal, ColaRedis
from dtgen.adaptadores.salida.lectores.documentos import LectorDocumentos
from dtgen.adaptadores.salida.llm.ollama import OllamaChat, OllamaEmbeddings
from dtgen.adaptadores.salida.llm.openai_compatible import OpenAICompatibleChat
from dtgen.adaptadores.salida.llm.simulado import ChatSimulado
from dtgen.adaptadores.salida.recuperacion.bm25 import RecuperadorBM25
from dtgen.adaptadores.salida.recuperacion.qdrant import RecuperadorQdrant
from dtgen.adaptadores.salida.render.diagramas import RenderDiagramas
from dtgen.adaptadores.salida.render.docx import ExportadorDocx
from dtgen.adaptadores.salida.render.markdown import ExportadorMarkdown
from dtgen.adaptadores.salida.render.pptx import ExportadorPptx
from dtgen.aplicacion.entrega import ServicioEntrega
from dtgen.aplicacion.generar_dt import ConfigGeneracion, GenerarDisenoTecnico
from dtgen.aplicacion.puertos import ModeloChat, Recuperador
from dtgen.aplicacion.servicio_revision import ServicioRevision
from dtgen.aplicacion.servicio_trabajos import AlmacenDT, ServicioTrabajos
from dtgen.config import Ajustes

log = logging.getLogger("dtgen")


@dataclass
class Contenedor:
    ajustes: Ajustes
    generador: GenerarDisenoTecnico
    trabajos: ServicioTrabajos
    revision: ServicioRevision
    cola: ColaLocal | ColaRedis
    entrega: ServicioEntrega | None = None

    def preparar(self, intentos: int = 30, espera: float = 5) -> None:
        """Indexa el conocimiento. Si el RAG semántico no responde, cae a BM25 para no bloquear."""
        for i in range(1, intentos + 1):
            try:
                n = self.generador.preparar()
                log.info("Conocimiento indexado: %d fragmentos (%s)", n, type(self.generador.recuperador).__name__)
                return
            except Exception as e:
                log.warning("RAG no disponible (intento %d/%d): %s", i, intentos, e)
                time.sleep(espera)
        log.error("Se usará BM25 como respaldo")
        self.generador.recuperador = RecuperadorBM25()
        self.generador.preparar()


def _chat(a: Ajustes) -> ModeloChat:
    if a.llm_backend == "simulado":
        return ChatSimulado()
    if a.llm_backend == "openai":
        return OpenAICompatibleChat(a.llm_url, a.llm_api_key, a.temperatura)
    if a.llm_backend == "ollama":
        return OllamaChat(a.llm_url, a.temperatura, a.num_ctx, a.think, num_gpu=a.num_gpu)
    raise ValueError(f"DTGEN_LLM_BACKEND desconocido: {a.llm_backend}")


def _recuperador(a: Ajustes) -> Recuperador:
    if a.recuperador == "qdrant":
        return RecuperadorQdrant(a.qdrant_url, OllamaEmbeddings(a.embeddings_url, a.embeddings_modelo))
    if a.recuperador == "bm25":
        return RecuperadorBM25()
    raise ValueError(f"DTGEN_RECUPERADOR desconocido: {a.recuperador}")


def construir(ajustes: Ajustes | None = None) -> Contenedor:
    a = ajustes or Ajustes()
    conocimiento = RepositorioConocimientoFS(a.conocimiento_dir)
    generador = GenerarDisenoTecnico(
        chat=_chat(a), conocimiento=conocimiento, recuperador=_recuperador(a),
        config=ConfigGeneracion(modelos=a.modelos(), reintentos=a.reintentos,
                                chunk_chars=a.chunk_chars, rag_top_k=a.rag_top_k),
    )
    repo = RepositorioTrabajosFS(a.datos_dir)
    render = RenderDiagramas()
    exportadores = [ExportadorMarkdown(), ExportadorDocx(render), ExportadorPptx(render)]
    almacen = AlmacenDT(repo, exportadores)
    if a.cola == "redis":
        cola = ColaRedis(a.redis_url)
    elif a.cola == "local":
        cola = ColaLocal(hilos=a.hilos)
    else:
        raise ValueError(f"DTGEN_COLA desconocida: {a.cola}")
    trabajos = ServicioTrabajos(repo, LectorDocumentos(), generador, almacen, cola,
                                max_bytes=a.max_mb * 1024 * 1024)
    if isinstance(cola, ColaLocal):
        cola.procesar = trabajos.procesar
    entrega = ServicioEntrega(almacen, render, {e.extension: e for e in exportadores})
    return Contenedor(a, generador, trabajos, ServicioRevision(almacen, conocimiento), cola, entrega)
