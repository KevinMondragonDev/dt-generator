"""Conocimiento de la organización desde una carpeta: catálogo YAML, reglas YAML y estándares .md/.txt."""
from pathlib import Path

import yaml

from dtgen.dominio.modelos import DefinicionDecision, Regla


class RepositorioConocimientoFS:
    def __init__(self, carpeta: str | Path):
        self.carpeta = Path(carpeta)

    def _yaml(self, nombre: str):
        return yaml.safe_load((self.carpeta / nombre).read_text(encoding="utf-8")) or {}

    def catalogo(self) -> list[DefinicionDecision]:
        return [DefinicionDecision(clave, d["pregunta"], dict(d["opciones"]), bool(d.get("politica", False)),
                                   d.get("por_defecto"), {k: list(v) for k, v in (d.get("senales") or {}).items()})
                for clave, d in self._yaml("catalogo_decisiones.yaml").items()]

    def infraestructura(self) -> dict:
        ruta = self.carpeta / "infraestructura.yaml"
        return self._yaml("infraestructura.yaml") if ruta.is_file() else {}

    def reglas(self) -> list[Regla]:
        return [Regla(r["nombre"], r.get("si") or {}, r.get("agregar") or {}, r.get("fijar") or {})
                for r in self._yaml("reglas.yaml")]

    def estandares(self) -> str:
        archivos = sorted([*self.carpeta.glob("*.md"), *self.carpeta.glob("*.txt")])
        return "\n\n".join(p.read_text(encoding="utf-8") for p in archivos)
