from pathlib import Path

import pytest

from dtgen.config import Ajustes
from dtgen.contenedor import construir

RAIZ = Path(__file__).resolve().parent.parent
EJEMPLO = RAIZ / "ejemplos" / "portal_creditos.md"


@pytest.fixture
def ajustes(tmp_path) -> Ajustes:
    a = Ajustes()
    a.llm_backend, a.recuperador = "simulado", "bm25"
    a.conocimiento_dir, a.datos_dir, a.api_key = str(RAIZ / "conocimiento"), str(tmp_path), ""
    return a


@pytest.fixture
def contenedor(ajustes):
    return construir(ajustes)


@pytest.fixture
def documento() -> str:
    return EJEMPLO.read_text(encoding="utf-8")
