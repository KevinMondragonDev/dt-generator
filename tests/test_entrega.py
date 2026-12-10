import hashlib
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pptx import Presentation

from dtgen.adaptadores.entrada.api.app import crear_app
from dtgen.adaptadores.salida.render.diagramas import RenderDiagramas
from dtgen.dominio import revision as R
from dtgen.dominio.diagramas import diagramas_del_dt, distribuir, partir
from dtgen.dominio.verificacion import es_normativa

from .test_revision import _crear_y_esperar, _revisar_todo


@pytest.fixture
def dt(contenedor, documento):
    return contenedor.generador.ejecutar("Portal de Créditos", documento)


def _aprobado(dt, contenedor):
    _revisar_todo(dt, contenedor)
    R.aprobar(dt)
    dt.historial.append({"version": dt.version, "fecha": "2026-12-09T10:00:00", "autor": "ana.arquitecta",
                         "accion": "DT APROBADO"})
    return dt


# ---------- dominio ----------
def test_diagramas_coherentes_con_el_dt(dt):
    ctx, comp, desp, infra = diagramas_del_dt(dt)
    assert [d.clave for d in (ctx, comp, desp, infra)] == ["contexto", "componentes", "despliegue", "infraestructura"]
    assert {n.etiqueta for n in ctx.nodos if n.forma == "externo"} == set(dt.alcance.integraciones)
    assert {n.etiqueta for n in comp.nodos if n.forma not in ("actor", "externo")} == {c.nombre for c in dt.componentes}
    ambientes = [n.etiqueta for n in desp.nodos if n.forma == "ambiente"]
    assert ambientes == [a.upper() for a in dt.reglas.valor("ambientes")]
    assert desp.aristas[-1].etiqueta == dt.reglas.valor("estrategia_deploy").replace("_", "-")
    # toda arista une nodos existentes y el layout no superpone cajas
    for d in (ctx, comp, desp, infra):
        ids = {n.id for n in d.nodos}
        assert all(a.origen in ids and a.destino in ids for a in d.aristas)
        cajas = list(distribuir(d).cajas.values())
        for i, a in enumerate(cajas):
            for b in cajas[i + 1:]:
                assert a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y


def test_mermaid_del_dt_sale_del_mismo_modelo(dt):
    assert dt.diagrama == diagramas_del_dt(dt)[1].a_mermaid()


def test_partir_etiquetas():
    assert partir("Servicio de cálculo de ofertas") == ["Servicio de cálculo de", "ofertas"]
    assert partir("x " * 40, max_chars=10)[-1].endswith("…")


def test_normativas_no_son_sistemas_externos():
    assert es_normativa("ley de protección de datos personales") and es_normativa("PCI DSS")
    assert not es_normativa("buró de crédito") and not es_normativa("core bancario")


# ---------- render ----------
def test_svg_valido_y_escapado(dt):
    dt.alcance.integraciones.append('<script>alert("x")</script> & Co')
    for d in diagramas_del_dt(dt):
        svg = RenderDiagramas().svg(d)
        ET.fromstring(svg)  # XML bien formado
        assert "<script>" not in svg


def test_png(dt):
    png = RenderDiagramas().png(diagramas_del_dt(dt)[1])
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5000


# ---------- paquete ----------
def test_paquete_borrador_marcado(contenedor, dt):
    p = contenedor.entrega.paquete("", dt)
    assert p.nombre.endswith("_BORRADOR.zip")
    z = zipfile.ZipFile(io.BytesIO(p.contenido))
    leeme = next(n for n in z.namelist() if n.endswith("LEEME.md"))
    assert "BORRADOR" in z.read(leeme).decode()
    pptx = Presentation(io.BytesIO(z.read(next(n for n in z.namelist() if n.endswith(".pptx")))))
    assert any("BORRADOR" in sh.text_frame.text for sh in pptx.slides[0].shapes if sh.has_text_frame)


def test_paquete_aprobado_completo_e_integro(contenedor, dt):
    dt = _aprobado(dt, contenedor)
    p = contenedor.entrega.paquete("", dt)
    assert p.nombre == f"DT_Portal_de_Créditos_v{dt.version}.zip"
    z = zipfile.ZipFile(io.BytesIO(p.contenido))
    raiz = p.nombre[:-4] + "/"
    nombres = {n[len(raiz):] for n in z.namelist()}
    esperados = {"LEEME.md", "MANIFIESTO.sha256", "01_Diseno_Tecnico/DT_Portal_de_Créditos.docx",
                 "01_Diseno_Tecnico/DT_Portal_de_Créditos.md", "01_Diseno_Tecnico/DT_Portal_de_Créditos.json",
                 "03_Presentacion/Presentacion_Portal_de_Créditos.pptx", "04_Trazabilidad/requerimientos.csv",
                 "05_Auditoria/historial.json", "06_Infraestructura/plan_infraestructura.json",
                 "06_Infraestructura/subredes.csv", "06_Infraestructura/terraform/README.md"}
    esperados |= {f"06_Infraestructura/terraform/envs/{a}/{f}" for a in dt.reglas.valor("ambientes")
                  for f in ("backend.tf", "terraform.tfvars")}
    esperados |= {f"02_Diagramas/{i}_{k}.{e}" for i, k in enumerate(["contexto", "componentes", "despliegue", "infraestructura"], 1)
                  for e in ("svg", "png", "mmd")}
    assert esperados <= nombres
    # el manifiesto verifica cada archivo
    for linea in z.read(raiz + "MANIFIESTO.sha256").decode().splitlines():
        huella, ruta = linea.split("  ", 1)
        assert hashlib.sha256(z.read(raiz + ruta)).hexdigest() == huella
    leeme = z.read(raiz + "LEEME.md").decode()
    assert "APROBADO** por **ana.arquitecta" in leeme and "✘" not in leeme
    # Word con los 4 diagramas incrustados; PowerPoint con 14 diapositivas
    doc = Document(io.BytesIO(z.read(raiz + "01_Diseno_Tecnico/DT_Portal_de_Créditos.docx")))
    assert len(doc.inline_shapes) == 4
    assert "ana.arquitecta" in "".join(c.text for t in doc.tables for f in t.rows for c in f.cells)
    pptx = Presentation(io.BytesIO(z.read(raiz + "03_Presentacion/Presentacion_Portal_de_Créditos.pptx")))
    assert len(pptx.slides) == 14
    textos = " ".join(sh.text_frame.text for s in pptx.slides for sh in s.shapes if sh.has_text_frame)
    assert "BORRADOR" not in textos and "ana.arquitecta" in textos
    csv_ = z.read(raiz + "04_Trazabilidad/requerimientos.csv").decode("utf-8-sig")
    assert csv_.splitlines()[0] == "ID;Tipo;Descripción;Origen;Componentes" and "RF-01" in csv_


# ---------- API ----------
def test_api_entrega(contenedor, documento):
    with TestClient(crear_app(contenedor)) as c:
        idt = _crear_y_esperar(c, documento)
        r = c.get(f"/dts/{idt}/paquete.zip")
        assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
        assert "filename*=UTF-8''" in r.headers["content-disposition"]
        z = zipfile.ZipFile(io.BytesIO(r.content))
        assert any(n.endswith("05_Auditoria/llamadas_llm.jsonl") for n in z.namelist())
        assert c.get(f"/dts/{idt}/diagramas/contexto.svg").headers["content-type"].startswith("image/svg+xml")
        r = c.get(f"/dts/{idt}/diagramas/despliegue.png?descargar=true")
        assert r.content[:4] == b"\x89PNG" and "attachment" in r.headers["content-disposition"]
        assert c.get(f"/dts/{idt}/diagramas/componentes.mmd").text.startswith("flowchart LR")
        assert c.get(f"/dts/{idt}/diagramas/otro.svg").status_code == 422
        assert c.get(f"/dts/{idt}/resultado.pptx").content[:2] == b"PK"
        assert c.get("/dts/" + "0" * 32 + "/paquete.zip").status_code == 404
