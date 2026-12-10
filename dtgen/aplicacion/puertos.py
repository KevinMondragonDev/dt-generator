"""Puertos (interfaces) que la aplicación necesita del mundo exterior.

Los adaptadores en `dtgen.adaptadores.salida` los implementan. La aplicación y el
dominio nunca importan un adaptador: solo dependen de estos contratos.
"""
from typing import Protocol

from dtgen.dominio.modelos import DefinicionDecision, DisenoTecnico, Regla, Trabajo


class ModeloChat(Protocol):
    """LLM que devuelve texto JSON forzado por un JSON Schema."""
    def chat(self, tarea: str, modelo: str, mensajes: list[dict], esquema: dict) -> str: ...


class Embeddings(Protocol):
    def vectorizar(self, textos: list[str]) -> list[list[float]]: ...


class Recuperador(Protocol):
    """RAG: indexa fragmentos de conocimiento y recupera los más relevantes."""
    def indexar(self, fragmentos: list[str]) -> None: ...
    def buscar(self, consulta: str, k: int) -> list[str]: ...


class RepositorioConocimiento(Protocol):
    """Estándares y políticas de la organización (catálogo, reglas, documentos)."""
    def catalogo(self) -> list[DefinicionDecision]: ...
    def reglas(self) -> list[Regla]: ...
    def estandares(self) -> str: ...
    def infraestructura(self) -> dict: ...


class Exportador(Protocol):
    """Convierte el DT a un formato descargable (md, docx, ...)."""
    extension: str
    tipo_mime: str
    def exportar(self, dt: DisenoTecnico) -> bytes: ...


class ColaTrabajos(Protocol):
    """Distribuye trabajos a los workers (en proceso o Redis para escalar horizontalmente)."""
    def encolar(self, id_trabajo: str) -> None: ...


class LectorDocumentos(Protocol):
    extensiones: tuple[str, ...]
    def leer(self, nombre_archivo: str, contenido: bytes) -> str: ...


class RepositorioTrabajos(Protocol):
    def guardar(self, trabajo: Trabajo) -> None: ...
    def obtener(self, id_trabajo: str) -> Trabajo | None: ...
    def listar(self) -> list[Trabajo]: ...
    def guardar_archivo(self, id_trabajo: str, nombre: str, contenido: bytes) -> None: ...
    def leer_archivo(self, id_trabajo: str, nombre: str) -> bytes | None: ...


class RenderDiagramas(Protocol):
    """Dibuja un `dominio.diagramas.Diagrama` en formatos para documentos y presentaciones."""

    def svg(self, diagrama) -> str: ...

    def png(self, diagrama, escala: float = 2.0) -> bytes: ...
