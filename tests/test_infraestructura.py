"""Plan de infraestructura: proveedor por política, red sin solapes, workspaces, Terraform y edición."""
import ipaddress
import itertools

import pytest
from fastapi.testclient import TestClient

from dtgen.adaptadores.entrada.api.app import crear_app
from dtgen.dominio import infraestructura as I
from dtgen.dominio import revision as R
from dtgen.dominio.modelos import DefinicionDecision
from dtgen.dominio.servicios import decidir_por_politica

from .test_revision import _crear_y_esperar


@pytest.fixture
def cfg(contenedor):
    return contenedor.revision.conocimiento.infraestructura()


@pytest.fixture
def dt(contenedor, documento):
    return contenedor.generador.ejecutar("Portal de Créditos", documento)


def _proveedor(dt, opcion):
    next(d for d in dt.decisiones if d.clave == "proveedor_nube").opcion = opcion


# ---------- decisión de política ----------
DEF = DefinicionDecision("proveedor_nube", "¿Dónde?", {"aws": "", "azure": "", "gcp": "", "on_premise": ""},
                         politica=True, por_defecto="azure",
                         senales={"aws": ["aws"], "gcp": ["google cloud"], "on_premise": ["on-premise", "openshift"]})


@pytest.mark.parametrize("texto,esperado,alerta", [
    ("Portal de créditos sin mención de nube", "azure", False),
    ("Se desplegará en AWS por contrato vigente", "aws", False),
    ("Corre en nuestro centro on-premise con OpenShift", "on_premise", False),
    ("Evaluamos AWS y Google Cloud", "azure", True),     # ambiguo: estándar si no está entre ellas -> primera + alerta
    ("Los claws del gato", "azure", False),               # 'aws' dentro de otra palabra no cuenta
])
def test_proveedor_por_politica_no_por_ia(texto, esperado, alerta):
    d, a = decidir_por_politica(DEF, texto)
    assert d.origen == "politica" and not d.revisada
    assert (d.opcion == esperado) if not alerta else (d.opcion in ("aws", "gcp") and a is not None)
    assert (a is not None) == alerta


def test_generacion_no_pregunta_proveedor_a_la_ia(dt):
    d = next(d for d in dt.decisiones if d.clave == "proveedor_nube")
    assert d.opcion == "azure" and d.origen == "politica"
    assert not any("proveedor_nube" in str(llamada.get("tarea", "")) for llamada in dt.traza_llm)
    assert any(a.tipo == "infraestructura" and not a.resuelta for a in dt.alertas)  # confirmar el bloque en el IPAM


# ---------- red ----------
@pytest.mark.parametrize("proveedor", ["aws", "azure", "gcp", "on_premise"])
def test_red_sin_solapes_y_dentro_del_bloque(dt, cfg, proveedor):
    _proveedor(dt, proveedor)
    plan = I.planificar(dt, cfg)
    bloque = ipaddress.ip_network(plan["parametros"]["bloque"])
    assert bloque.subnet_of(ipaddress.ip_network(cfg["red"]["supernet"]))
    redes_amb = [ipaddress.ip_network(a["cidr"]) for a in plan["ambientes"]]
    assert all(r.subnet_of(bloque) for r in redes_amb)
    assert not any(a.overlaps(b) for a, b in itertools.combinations(redes_amb, 2))
    for a, red in zip(plan["ambientes"], redes_amb):
        subs = [ipaddress.ip_network(s["cidr"]) for s in a["subredes"]]
        assert all(s.subnet_of(red) for s in subs)
        assert not any(x.overlaps(y) for x, y in itertools.combinations(subs, 2))
        # cada nivel tiene una subred por zona
        for nivel in {s["nivel"] for s in a["subredes"]}:
            assert sorted(s["zona"] for s in a["subredes"] if s["nivel"] == nivel) == sorted(a["zonas"])
    assert ("endpoints" in {s["nivel"] for s in plan["ambientes"][0]["subredes"]}) == (proveedor != "on_premise")


def test_zonas_segun_criticidad_y_workspaces(dt, cfg):
    plan = I.planificar(dt, cfg)
    por_nombre = {a["nombre"]: a for a in plan["ambientes"]}
    assert len(por_nombre["prod"]["zonas"]) == 3 and len(por_nombre["dev"]["zonas"]) == 1   # criticidad alta
    assert len(por_nombre["uat"]["zonas"]) == 3                                              # réplica de producción
    assert por_nombre["prod"]["unidad"] == "sub-corp-creditos-prod" and por_nombre["prod"]["agrupacion"].endswith("Prod")
    assert {a["workspace"] for a in plan["ambientes"]} == {f"creditos-{x}" for x in dt.reglas.valor("ambientes")}
    dt.contexto.criticidad = "baja"
    plan = I.planificar(dt, cfg)
    assert len(plan["ambientes"][-1]["zonas"]) == 1 and plan["parametros"]["region_dr"] is None


def test_servicios_flujos_y_conectividad(dt, cfg):
    _proveedor(dt, "aws")
    plan = I.planificar(dt, cfg)
    servicios = {s["clave"]: s["servicio"] for s in plan["servicios"]}
    assert servicios["postgresql"] == "Amazon RDS for PostgreSQL" and "waf" in servicios
    conect = {c["sistema"]: c["via"] for c in plan["conectividad"]}
    assert "Direct Connect" in conect["Core bancario"]                    # sistema interno -> enlace privado
    assert "NAT" in conect["Buró de crédito"]                             # SaaS externo -> salida con lista blanca
    assert plan["flujos"][-1]["motivo"].startswith("DENEGADO")            # denegar por defecto
    assert any(f["puerto"] == "5432/TCP" for f in plan["flujos"])


def test_bloque_invalido_o_pequeno(dt, cfg):
    for bloque, motivo in [("8.8.0.0/16", "privado"), ("10.0.0.0/22", "pequeño"), ("10.1.2.3/16", "inválido")]:
        with pytest.raises(I.ErrorInfraestructura, match=motivo):
            I.planificar(dt, cfg, {"bloque": bloque})


def test_terraform_por_ambiente_sin_secretos(dt, cfg):
    for proveedor, marca in [("aws", 'backend "s3"'), ("azure", 'backend "azurerm"'), ("gcp", 'backend "gcs"'),
                             ("on_premise", 'backend "remote"')]:
        _proveedor(dt, proveedor)
        archivos = I.archivos_iac(I.planificar(dt, cfg))
        prod = archivos["envs/prod/backend.tf"]
        assert marca in prod and "$" not in prod and ("creditos/prod" in prod or "creditos-prod" in prod)
        tfvars = archivos["envs/prod/terraform.tfvars"]
        assert 'ambiente  = "prod"' in tfvars and "subredes" in tfvars
        assert not any(p in (prod + tfvars).lower() for p in ("password", "secret_key", "access_key"))


# ---------- revisión ----------
def test_editar_bloque_resuelve_alerta_y_se_conserva_al_recalcular(contenedor, dt, cfg):
    R.editar_infraestructura(dt, cfg, bloque="10.70.0.0/17", region="westeurope")
    assert dt.infraestructura["parametros"]["bloque"] == "10.70.0.0/17" and dt.infraestructura["bloque_confirmado"]
    assert dt.infraestructura["ambientes"][0]["cidr"] == "10.70.0.0/19"
    assert all(a.resuelta for a in dt.alertas if a.tipo == "infraestructura")
    _proveedor(dt, "gcp")  # cambiar el proveedor recalcula, conservando lo que fijó el arquitecto
    R.recalcular(dt, contenedor.revision.conocimiento.reglas(), cfg)
    assert dt.infraestructura["proveedor"] == "gcp" and dt.infraestructura["parametros"]["bloque"] == "10.70.0.0/17"
    assert dt.infraestructura["parametros"]["region"] == cfg["proveedores"]["gcp"]["region"]  # 'westeurope' era de Azure
    with pytest.raises(R.ErrorRevision):
        R.editar_infraestructura(dt, cfg, bloque="10.70.0.0/24")


def test_puerta_controles_exige_infraestructura(dt):
    dt.infraestructura = {}
    controles = next(p for p in R.evaluar_puertas(dt) if p.clave == "controles")
    assert not controles.ok and "infraestructura" in controles.detalle


def test_api_infraestructura(contenedor, documento):
    with TestClient(crear_app(contenedor)) as c:
        idt = _crear_y_esperar(c, documento)
        v = c.get(f"/dts/{idt}/dt").json()
        cab = {"X-Autor": "ana"}
        r = c.patch(f"/dts/{idt}/infraestructura", json={"version": v["dt"]["version"], "bloque": "1.2.3/99"}, headers=cab)
        assert r.status_code == 422
        r = c.patch(f"/dts/{idt}/infraestructura", json={"version": v["dt"]["version"], "bloque": "10.0.0.0/22"}, headers=cab)
        assert r.status_code in (400, 409, 422) and "pequeño" in r.text
        r = c.patch(f"/dts/{idt}/infraestructura", json={"version": v["dt"]["version"], "bloque": "10.72.0.0/17"}, headers=cab)
        assert r.status_code == 200 and r.json()["dt"]["infraestructura"]["parametros"]["bloque"] == "10.72.0.0/17"
        r = c.get(f"/dts/{idt}/diagramas/infraestructura.svg")
        assert r.status_code == 200 and "10.72." in r.text
