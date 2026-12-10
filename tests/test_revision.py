import copy

import pytest
from fastapi.testclient import TestClient

from dtgen.adaptadores.entrada.api.app import crear_app
from dtgen.dominio import revision as R
from dtgen.dominio.modelos import DisenoTecnico


@pytest.fixture
def dt(contenedor, documento) -> DisenoTecnico:
    return contenedor.generador.ejecutar("Portal", documento)


def _revisar_todo(dt: DisenoTecnico, contenedor) -> None:
    """Simula a un arquitecto que resuelve todo lo pendiente."""
    for i, a in enumerate(dt.alertas):
        if not a.resuelta:
            R.resolver_alerta(dt, i, "Revisado con negocio")
    while dt.por_confirmar:
        R.resolver_por_confirmar(dt, 0, "descartar")
    for d in dt.decisiones:
        R.confirmar_decision(dt, d.clave)
    for i, _ in enumerate(dt.preguntas):
        R.responder_pregunta(dt, i, "", diferir=True)
    R.recalcular(dt, contenedor.revision.conocimiento.reglas())


def test_borrador_recien_generado_no_es_aprobable(dt):
    puertas = {p.clave: p for p in R.evaluar_puertas(dt)}
    assert puertas["trazabilidad"].ok and puertas["controles"].ok and puertas["requerimientos"].ok
    for clave in ("alertas", "decisiones", "preguntas", "por_confirmar"):
        assert not puertas[clave].ok, clave
    with pytest.raises(R.ErrorRevision, match="No se puede aprobar"):
        R.aprobar(dt)


def test_aprobacion_tras_revision_y_bloqueo(dt, contenedor):
    _revisar_todo(dt, contenedor)
    assert R.puede_aprobar(dt)
    R.aprobar(dt)
    assert dt.estado == "aprobado"
    with pytest.raises(R.ErrorRevision, match="aprobado"):
        R.confirmar_decision(dt, dt.decisiones[0].clave)
    R.reabrir(dt)
    assert dt.estado == "en_revision"


def test_cambiar_decision_valida_catalogo_y_recalcula_reglas(dt, contenedor):
    catalogo = contenedor.revision.conocimiento.catalogo()
    reglas = contenedor.revision.conocimiento.reglas()
    with pytest.raises(R.ErrorRevision, match="no permitida"):
        R.cambiar_decision(dt, catalogo, "patron_arquitectura", "mainframe", "x")
    with pytest.raises(R.ErrorRevision, match="justificación"):
        R.cambiar_decision(dt, catalogo, "patron_arquitectura", "microservicios", " ")
    R.cambiar_decision(dt, catalogo, "patron_arquitectura", "microservicios", "Tres dominios independientes")
    R.recalcular(dt, reglas)
    assert dt.reglas.valor("plataforma_base").startswith("Kubernetes")
    assert "Service mesh con mTLS entre servicios" in dt.reglas.lista("plataforma")
    d = next(x for x in dt.decisiones if x.clave == "patron_arquitectura")
    assert d.revisada and d.origen == "arquitecto"


def test_editar_contexto_recalcula_deploy(dt, contenedor):
    assert dt.reglas.valor("estrategia_deploy") == "blue_green"
    R.editar_contexto(dt, {"criticidad": "media"})
    R.recalcular(dt, contenedor.revision.conocimiento.reglas())
    assert dt.reglas.valor("estrategia_deploy") == "canary"
    with pytest.raises(R.ErrorRevision):
        R.editar_contexto(dt, {"criticidad": "extrema"})
    with pytest.raises(R.ErrorRevision):
        R.editar_contexto(dt, {"nombre": "x"})


def test_incluir_requerimiento_dudoso_exige_componente(dt, contenedor):
    with pytest.raises(R.ErrorRevision, match="componentes"):
        R.resolver_por_confirmar(dt, 0, "incluir", "no_funcional", [])
    req = R.resolver_por_confirmar(dt, 0, "incluir", "no_funcional", ["API Originación"])
    assert req.id == "RNF-06" and req.origen == "arquitecto"
    R.recalcular(dt, contenedor.revision.conocimiento.reglas())
    assert dt.trazabilidad["RNF-06"] == ["API Originación"]


def test_quitar_cobertura_rompe_puerta_y_reasignar_la_repara(dt, contenedor):
    reglas = contenedor.revision.conocimiento.reglas()
    R.asignar_cobertura(dt, "RF-09", ["Portal Web Cliente"])
    R.recalcular(dt, reglas)
    assert dt.trazabilidad["RF-09"] == ["Portal Web Cliente"]
    with pytest.raises(R.ErrorRevision):
        R.asignar_cobertura(dt, "RF-99", ["Portal Web Cliente"])
    with pytest.raises(R.ErrorRevision):
        R.asignar_cobertura(dt, "RF-09", ["Inexistente"])


def test_serializacion_ida_y_vuelta(dt):
    copia = DisenoTecnico.desde_dict(copy.deepcopy(dt.a_dict()))
    assert copia.a_dict() == dt.a_dict()


# ---------- API ----------
def _crear_y_esperar(c, documento):
    import time
    r = c.post("/dts", files={"archivo": ("req.md", documento.encode(), "text/markdown")})
    idt = r.json()["id"]
    for _ in range(200):
        if c.get(f"/dts/{idt}").json()["estado"] == "completado":
            return idt
        time.sleep(0.05)
    raise AssertionError("no terminó")


def test_flujo_de_revision_por_api(contenedor, documento):
    with TestClient(crear_app(contenedor)) as c:
        idt = _crear_y_esperar(c, documento)
        v = c.get(f"/dts/{idt}/dt").json()
        assert v["aprobable"] is False and v["dt"]["version"] == 1
        assert {d["clave"] for d in c.get("/catalogo").json()} >= {"patron_arquitectura", "autenticacion"}

        # aprobar antes de tiempo -> 422 con las puertas que fallan
        r = c.post(f"/dts/{idt}/aprobar", json={"version": 1})
        assert r.status_code == 422 and "No se puede aprobar" in r.json()["detail"]

        # conflicto de versión (bloqueo optimista)
        assert c.post(f"/dts/{idt}/decisiones/confirmar-todas", json={"version": 99}).status_code == 409

        h = {"X-Usuario": "ana.arquitecta"}
        v = c.post(f"/dts/{idt}/decisiones/confirmar-todas", json={"version": 1}, headers=h).json()
        for i, a in enumerate(v["dt"]["alertas"]):
            if not a["resuelta"]:
                v = c.post(f"/dts/{idt}/alertas/{i}/resolver",
                           json={"version": v["dt"]["version"], "nota": "Validado"}, headers=h).json()
        while v["dt"]["por_confirmar"]:
            v = c.post(f"/dts/{idt}/por-confirmar/0",
                       json={"version": v["dt"]["version"], "accion": "descartar"}, headers=h).json()
        for i, _ in enumerate(v["dt"]["preguntas"]):
            v = c.post(f"/dts/{idt}/preguntas/{i}",
                       json={"version": v["dt"]["version"], "respuesta": "Se define en sprint 0", "diferir": True},
                       headers=h).json()
        assert v["aprobable"] is True
        v = c.post(f"/dts/{idt}/aprobar", json={"version": v["dt"]["version"]}, headers=h).json()
        assert v["dt"]["estado"] == "aprobado"
        assert v["dt"]["historial"][-1]["autor"] == "ana.arquitecta"

        # bloqueado tras aprobar
        r = c.patch(f"/dts/{idt}/contexto", json={"version": v["dt"]["version"], "criticidad": "baja"})
        assert r.status_code == 422

        # descargas
        docx = c.get(f"/dts/{idt}/resultado.docx")
        assert docx.status_code == 200 and docx.content[:2] == b"PK"
        md = c.get(f"/dts/{idt}/resultado.md").text
        assert "**APROBADO**" in md and "ana.arquitecta" in md
        assert c.get(f"/dts/{idt}").json()["estado_dt"] == "aprobado"

        m = c.get("/metricas").text
        assert 'dtgen_dts{estado="aprobado"} 1' in m and "dtgen_llm_llamadas_total" in m
        assert c.get("/salud").headers["x-request-id"]


def test_validacion_de_cuerpos(contenedor, documento):
    with TestClient(crear_app(contenedor)) as c:
        idt = _crear_y_esperar(c, documento)
        assert c.patch(f"/dts/{idt}/contexto", json={"version": 1, "criticidad": "extrema"}).status_code == 422
        assert c.put(f"/dts/{idt}/decisiones/base_datos",
                     json={"version": 1, "opcion": "oracle", "justificacion": "x"}).status_code == 422
        assert c.get(f"/dts/{'0' * 32}/dt").status_code == 404
