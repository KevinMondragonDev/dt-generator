from dtgen.dominio.modelos import Alcance, Componente, Contexto, Regla, Requerimiento
from dtgen.dominio.servicios import (MotorReglas, consolidar_requerimientos, diagrama_mermaid,
                                     matriz_trazabilidad, no_cubiertos)
from dtgen.dominio.texto import fragmentar
from dtgen.dominio.verificacion import (Alerta, cifras_no_respaldadas, cita_respaldada, corregir_contexto,
                                        ids_citados, indice_confianza)


def test_consolidar_deduplica_y_numera():
    reqs = consolidar_requerimientos([
        ("funcional", "El sistema debe permitir al cliente registrarse con correo"),
        ("funcional", "El sistema debe permitir que el cliente se registre con su correo"),  # duplicado
        ("no_funcional", "Disponible 24x7"),
        ("funcional", "Consultar el buró de crédito"),
    ])
    assert [r.id for r in reqs] == ["RF-01", "RNF-01", "RF-02"]


def test_motor_reglas_condiciones():
    reglas = [
        Regla("base", {}, {"seguridad": ["TLS"]}, {"deploy": "rolling"}),
        Regla("pii", {"pii": True}, {"seguridad": ["Cifrado", "TLS"]}, {}),
        Regla("alta", {"criticidad": ["alta"]}, {}, {"deploy": "blue_green"}),
        Regla("volumen", {"usuarios_min": 1000}, {"plataforma": ["Autoescalado"]}, {}),
        Regla("nunca", {"pii": False}, {"seguridad": ["X"]}, {}),
    ]
    r = MotorReglas(reglas).evaluar({"pii": True, "criticidad": "alta", "usuarios": 2000})
    assert r.lista("seguridad") == ["TLS", "Cifrado"]          # sin duplicados
    assert r.valor("deploy") == "blue_green"                    # la última regla gana
    assert r.lista("plataforma") == ["Autoescalado"]
    assert r.aplicadas == ["base", "pii", "alta", "volumen"]
    assert r.listas["seguridad"][1].regla == "pii"             # origen auditable


def test_trazabilidad():
    reqs = [Requerimiento("RF-01", "funcional", "a"), Requerimiento("RF-02", "funcional", "b")]
    comps = [Componente("API", "backend", "x", ["RF-01"])]
    assert matriz_trazabilidad(reqs, comps) == {"RF-01": ["API"], "RF-02": []}
    assert no_cubiertos(reqs, comps) == ["RF-02"]


def test_diagrama_sin_duplicados_y_actor_al_frontend_afin():
    alcance = Alcance(["Analista de crédito"], [], ["Buró de crédito"])
    comps = [Componente("Portal Cliente", "frontend", "clientes", []),
             Componente("Backoffice Analistas", "frontend", "analistas", []),
             Componente("API", "backend", "", []),
             Componente("Adaptador Buró", "integracion", "consulta al buró", [])]
    d = diagrama_mermaid(alcance, comps)
    assert d.startswith("flowchart LR")
    assert "act_Analista_de_crédito --> Backoffice_Analistas" in d
    assert "Portal_Cliente" in d and "act_Analista_de_crédito --> Portal_Cliente" not in d
    assert "Adaptador_Buró -.-> ext_Buró_de_crédito" in d
    assert len(d.splitlines()) == len(set(d.splitlines()))


def test_fragmentar_respeta_tamano_y_titulo():
    texto = "# Título\n\n" + "\n\n".join(f"Párrafo {i} " + "x" * 300 for i in range(10))
    frags = fragmentar(texto, 1000)
    assert len(frags) > 1
    assert all(len(f) <= 1400 for f in frags)
    assert frags[1].startswith("[Título]")


# ---------- anti-alucinación ----------
def test_cita_respaldada():
    fuente = "El cliente puede aceptar o rechazar la oferta. Después sube sus documentos."
    assert cita_respaldada("el cliente puede aceptar o rechazar la oferta", fuente)
    assert cita_respaldada("El cliente puede aceptar, o rechazar, la oferta", fuente)  # puntuación
    assert not cita_respaldada("los contratos se registran en blockchain", fuente)
    assert not cita_respaldada("oferta", fuente)  # demasiado corta


def test_corregir_contexto_hacia_lo_seguro():
    ctx = Contexto(contiene_pii=False, datos_financieros=False, exposicion="interna",
                   criticidad="baja", usuarios_concurrentes=50)
    doc = ("Portal web para clientes desde el celular. Se registran con correo y teléfono. "
           "Solicitan un crédito y se calcula la tasa. Disponible 24x7. Unas 2000 personas a la vez.")
    ctx, alertas = corregir_contexto(ctx, doc)
    assert (ctx.contiene_pii, ctx.datos_financieros, ctx.exposicion, ctx.criticidad) == (True, True, "internet", "alta")
    assert ctx.usuarios_concurrentes == 2000
    assert len(alertas) == 5 and all(a.tipo == "contexto" for a in alertas)


def test_corregir_contexto_no_toca_si_es_coherente():
    ctx = Contexto(True, True, "internet", "alta", 2000)
    _, alertas = corregir_contexto(ctx, "Portal web, correo, crédito, tasa, 24x7, 2000 personas")
    assert alertas == []


def test_cifras_y_referencias():
    assert cifras_no_respaldadas("Responde en 2 s con 99.95% y 2000 usuarios", "2000 personas en 2 segundos") == ["99.95"]
    assert ids_citados("según RF-01 y RNF-12, no RFX-1") == ["RF-01", "RNF-12"]


def test_indice_confianza():
    assert indice_confianza([]) == 100
    assert indice_confianza([Alerta("x", "alta", ""), Alerta("x", "baja", "")]) == 83
    assert indice_confianza([Alerta("x", "alta", "")] * 10) == 0


def test_calibracion_modelo_real_parafrasis_anclada_en_cifras():
    """Caso visto con qwen3:4b real: cita literal + descripción parafraseada. Antes se descartaba."""
    from dtgen.dominio.verificacion import requerimiento_respaldado
    fuente = "- Se esperan unas 2000 personas usando el portal al mismo tiempo en campañas de marketing."
    cita = "Se esperan unas 2000 personas usando el portal al mismo tiempo en campañas de marketing."
    assert requerimiento_respaldado("El sistema debe soportar hasta 2000 personas simultáneamente", cita, fuente)
    # la misma cita no respalda una cifra inventada ni una descripción sin relación
    assert not requerimiento_respaldado("El sistema debe soportar hasta 5000 personas simultáneamente", cita, fuente)
    assert not requerimiento_respaldado("Usar blockchain para 2000 contratos", cita, fuente)
    # cita inventada: nunca pasa
    assert not requerimiento_respaldado("Soportar 2000 personas", "Se esperan 2000 personas en blockchain", fuente)


def test_calibracion_ids_no_son_cifras():
    from dtgen.dominio.verificacion import cifras_no_respaldadas
    assert cifras_no_respaldadas("Cumple RNF-03 y RF-01 con 24x7", "disponible 24x7") == []
    assert cifras_no_respaldadas("disponibilidad 25x7", "disponible 24x7") == ["25"]
