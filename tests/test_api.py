import time

from fastapi.testclient import TestClient

from dtgen.adaptadores.entrada.api.app import crear_app
from dtgen.contenedor import construir


def _esperar(cliente, id_trabajo, headers=None, segundos=20):
    fin = time.time() + segundos
    while time.time() < fin:
        t = cliente.get(f"/dts/{id_trabajo}", headers=headers).json()
        if t["estado"] in ("completado", "error"):
            return t
        time.sleep(0.1)
    raise AssertionError("el trabajo no terminó")


def test_flujo_completo(contenedor, documento):
    with TestClient(crear_app(contenedor)) as c:
        assert c.get("/salud").json()["llm"] == "simulado"
        r = c.post("/dts", files={"archivo": ("req.md", documento.encode(), "text/markdown")})
        assert r.status_code == 202
        t = _esperar(c, r.json()["id"])
        assert t["estado"] == "completado", t
        assert "confianza" in t["paso"]
        md = c.get(f"/dts/{t['id']}/resultado.md")
        assert md.status_code == 200 and "# Diseño Técnico" in md.text
        assert c.get(f"/dts/{t['id']}/resultado.json").json()["confianza"] > 0
        auditoria = c.get(f"/dts/{t['id']}/resultado.jsonl").text.splitlines()
        assert len(auditoria) >= 10
        assert len(c.get("/dts").json()) == 1
        assert r.headers["x-content-type-options"] == "nosniff"


def test_validaciones(contenedor):
    with TestClient(crear_app(contenedor)) as c:
        assert c.post("/dts", files={"archivo": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 422
        assert c.post("/dts", files={"archivo": ("x.md", b"", "text/markdown")}).status_code == 422
        assert c.get("/dts/../../etc/passwd").status_code == 404
        assert c.get("/dts/" + "f" * 32).status_code == 404
        assert c.get("/dts/" + "f" * 32 + "/resultado.exe").status_code == 404


def test_api_key(ajustes, documento):
    ajustes.api_key = "secreta"
    with TestClient(crear_app(construir(ajustes))) as c:
        assert c.get("/dts").status_code == 401
        assert c.get("/dts", headers={"X-API-Key": "mala"}).status_code == 401
        assert c.get("/dts", headers={"X-API-Key": "secreta"}).status_code == 200
        assert c.get("/salud").status_code == 200  # salud es pública


def test_documento_sin_requerimientos_queda_en_error(contenedor):
    with TestClient(crear_app(contenedor)) as c:
        assert c.post("/dts", files={"archivo": ("corto.md", b"# Nada", "text/markdown")}).status_code == 422
        texto = "# Acta\n\nReunión informativa del equipo sobre el clima y las vacaciones de fin de año.".encode()
        r = c.post("/dts", files={"archivo": ("acta.md", texto, "text/markdown")})
        t = _esperar(c, r.json()["id"])
        assert t["estado"] == "error" and "requerimientos" in t["error"]
        assert c.post(f"/dts/{t['id']}/reintentar").json()["estado"] in ("pendiente", "procesando", "error")
