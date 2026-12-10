"""Protege la regla hexagonal: las dependencias solo apuntan hacia adentro."""
import ast
from pathlib import Path

import pytest

PAQUETE = Path(__file__).resolve().parent.parent / "dtgen"

PROHIBIDOS = {
    "dominio": ("dtgen.aplicacion", "dtgen.adaptadores", "dtgen.contenedor", "dtgen.config",
                "pydantic", "fastapi", "httpx", "yaml", "jinja2", "PIL", "pptx", "docx"),
    "aplicacion": ("dtgen.adaptadores", "dtgen.contenedor", "dtgen.config", "fastapi", "httpx", "yaml", "jinja2",
                   "PIL", "pptx", "docx"),
}


def _imports(archivo: Path) -> set[str]:
    nombres = set()
    for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
        if isinstance(nodo, ast.Import):
            nombres |= {a.name for a in nodo.names}
        elif isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.level == 0:
            nombres.add(nodo.module)
    return nombres


@pytest.mark.parametrize("capa", PROHIBIDOS)
def test_capa_no_depende_de_capas_externas(capa):
    violaciones = [f"{f.name}: {i}" for f in (PAQUETE / capa).glob("*.py")
                   for i in _imports(f) if i.startswith(PROHIBIDOS[capa])]
    assert violaciones == []
