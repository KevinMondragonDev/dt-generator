import io
import json

import httpx
import pytest

from dtgen.adaptadores.salida.almacen.trabajos_fs import RepositorioTrabajosFS
from dtgen.adaptadores.salida.lectores.documentos import LectorDocumentos
from dtgen.adaptadores.salida.llm.ollama import OllamaChat
from dtgen.adaptadores.salida.llm.openai_compatible import OpenAICompatibleChat
from dtgen.adaptadores.salida.recuperacion.bm25 import RecuperadorBM25
from dtgen.adaptadores.salida.render.markdown import RenderizadorMarkdown
from dtgen.dominio.modelos import Trabajo


def test_ollama_envia_esquema_y_think():
    recibido = {}

    def handler(req: httpx.Request):
        recibido.update(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": '{"a":1}'}})

    chat = OllamaChat("http://x", num_ctx=4096, think=False)
    chat.cliente = httpx.Client(transport=httpx.MockTransport(handler))
    assert chat.chat("t", "qwen3:4b", [{"role": "user", "content": "hola"}], {"type": "object"}) == '{"a":1}'
    assert recibido["format"] == {"type": "object"} and recibido["think"] is False
    assert recibido["options"]["num_ctx"] == 4096 and recibido["stream"] is False
    assert "num_gpu" not in recibido["options"]

    cpu = OllamaChat("http://x", num_gpu=0)
    cpu.cliente = httpx.Client(transport=httpx.MockTransport(handler))
    cpu.chat("t", "m", [], {})
    assert recibido["options"]["num_gpu"] == 0


def test_openai_compatible_usa_json_schema():
    recibido = {}

    def handler(req: httpx.Request):
        recibido.update(json.loads(req.content))
        recibido["auth"] = req.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    chat = OpenAICompatibleChat("http://x/v1", api_key="k")
    chat.cliente = httpx.Client(transport=httpx.MockTransport(handler), headers=chat.cliente.headers)
    chat.chat("t", "m", [], {"type": "object"})
    assert recibido["response_format"]["type"] == "json_schema" and recibido["auth"] == "Bearer k"


def test_bm25_recupera_lo_relevante():
    r = RecuperadorBM25()
    r.indexar(["PostgreSQL es la base de datos estándar", "Kubernetes solo para microservicios", "Los clientes usan CIAM"])
    assert r.buscar("¿qué base de datos usamos?", 1) == ["PostgreSQL es la base de datos estándar"]
    assert r.buscar("zzz", 3) == []


def test_repositorio_trabajos_y_path_traversal(tmp_path):
    repo = RepositorioTrabajosFS(tmp_path)
    t = Trabajo(id="a" * 32, nombre="n", archivo="entrada.md", creado="1")
    repo.guardar(t)
    repo.guardar_archivo(t.id, "../../malo.txt", b"x")  # se reduce al nombre base
    assert repo.obtener(t.id).nombre == "n"
    assert (tmp_path / "trabajos" / t.id / "malo.txt").exists()
    with pytest.raises(ValueError):
        repo.leer_archivo("../fuera", "x")


def test_lector_docx():
    from docx import Document
    doc = Document()
    doc.add_heading("Requerimientos", level=1)
    doc.add_paragraph("El cliente debe poder pagar en línea.")
    buf = io.BytesIO()
    doc.save(buf)
    texto = LectorDocumentos().leer("x.docx", buf.getvalue())
    assert "# Requerimientos" in texto and "pagar en línea" in texto


def test_render_markdown(contenedor, documento):
    md = RenderizadorMarkdown().renderizar(contenedor.generador.ejecutar("Portal", documento))
    for seccion in ["## 8. Seguridad", "## 10. Deploy y ambientes", "## 13. Verificación anti-alucinación",
                    "```mermaid", "blue_green", "blockchain"]:
        assert seccion in md
