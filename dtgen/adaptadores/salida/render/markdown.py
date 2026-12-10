"""Exportador del DT a Markdown con plantilla Jinja2 (editable sin tocar código)."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from dtgen.dominio.modelos import DisenoTecnico
from dtgen.dominio import infraestructura as I
from dtgen.dominio.diagramas import diagrama_contexto, diagrama_despliegue, diagrama_infraestructura
from dtgen.dominio.revision import evaluar_puertas

PLANTILLAS = Path(__file__).parent / "plantillas"


def datos_plantilla(dt: DisenoTecnico) -> dict:
    datos = dt.a_dict()
    r = datos["reglas"]
    for k in ("seguridad", "plataforma", "deploy", "observabilidad"):
        r["listas"].setdefault(k, [])
    datos["v"] = {k: v["valor"] for k, v in r["valores"].items()}
    datos["origen"] = {k: v["regla"] for k, v in r["valores"].items()}
    datos["puertas"] = [vars(p) for p in evaluar_puertas(dt)]
    datos["diagrama_contexto"] = diagrama_contexto(dt).a_mermaid()
    datos["diagrama_despliegue"] = diagrama_despliegue(dt).a_mermaid()
    infra = diagrama_infraestructura(dt)
    datos["diagrama_infraestructura"] = infra.a_mermaid() if infra else ""
    datos["infra_resumen"] = I.resumen(dt.infraestructura)
    datos["infra_tablas"] = I.tablas(dt.infraestructura)
    return datos


class ExportadorMarkdown:
    extension = "md"
    tipo_mime = "text/markdown; charset=utf-8"

    def __init__(self, carpeta: str | Path = PLANTILLAS, plantilla: str = "dt.md.j2"):
        # autoescape desactivado a propósito: la salida es Markdown, no HTML
        self.env = Environment(loader=FileSystemLoader(str(carpeta)), trim_blocks=True,
                               lstrip_blocks=True, undefined=StrictUndefined, autoescape=False)
        # Texto del LLM/usuario dentro de tablas: sin saltos de línea y con '|' escapado
        self.env.filters["celda"] = lambda s: " ".join(str(s).split()).replace("|", "\\|")
        self.plantilla = plantilla

    def renderizar(self, dt: DisenoTecnico) -> str:
        return self.env.get_template(self.plantilla).render(**datos_plantilla(dt))

    def exportar(self, dt: DisenoTecnico) -> bytes:
        return self.renderizar(dt).encode("utf-8")


RenderizadorMarkdown = ExportadorMarkdown  # compatibilidad
