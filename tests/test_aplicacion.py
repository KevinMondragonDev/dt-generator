import json

import pytest
from pydantic import BaseModel

from dtgen.aplicacion.esquemas import esquema_componentes, esquema_decision
from dtgen.aplicacion.salida_estructurada import ErrorSalidaLLM, SalidaEstructurada, esquema_plano


class Simple(BaseModel):
    valor: int


class ChatGuionado:
    """Devuelve respuestas en orden y guarda lo que recibió."""
    def __init__(self, *respuestas):
        self.respuestas, self.recibidos = list(respuestas), []

    def chat(self, tarea, modelo, mensajes, esquema):
        self.recibidos.append(list(mensajes))
        return self.respuestas.pop(0)


def test_reintenta_con_el_error_como_retroalimentacion():
    chat = ChatGuionado('{"valor": "abc"}', '<think>hmm</think>```json\n{"valor": 7}\n```')
    llm = SalidaEstructurada(chat, {"x": "m"}, reintentos=3)
    assert llm.generar("t", "x", "sys", "prompt", Simple).valor == 7
    segundo = chat.recibidos[1]
    assert segundo[-2] == {"role": "assistant", "content": '{"valor": "abc"}'}
    assert "valor" in segundo[-1]["content"] and "no cumple" in segundo[-1]["content"]
    assert llm.traza[0]["intentos"] == 2
    assert len(llm.auditoria) == 2 and "error" in llm.auditoria[0]


def test_falla_tras_agotar_reintentos():
    llm = SalidaEstructurada(ChatGuionado("no json", "{}", "[]"), {"x": "m"}, reintentos=3)
    with pytest.raises(ErrorSalidaLLM):
        llm.generar("t", "x", "s", "p", Simple)
    assert llm.traza[0]["estado"].startswith("fallo")


def test_esquemas_cerrados_y_planos():
    s = json.dumps(esquema_plano(esquema_componentes(["RF-01", "RNF-01"])))
    assert "$ref" not in s and '"RF-01"' in s
    Decision = esquema_decision(["a", "b"])
    with pytest.raises(Exception):
        Decision(opcion="c", justificacion="x")


def test_errores_internos_no_exponen_detalles():
    from dtgen.aplicacion.servicio_trabajos import _mensaje_publico
    assert _mensaje_publico(ValueError("sin requerimientos")) == "sin requerimientos"
    msg = _mensaje_publico(FileNotFoundError(r"C:\ruta\secreta\archivo"))
    assert "secreta" not in msg and "FileNotFoundError" in msg


def test_generacion_completa_detecta_alucinaciones(contenedor, documento):
    ej = contenedor.generador.ejecutar_con_auditoria("Portal", documento)
    dt = ej.dt
    tipos = {a.tipo for a in dt.alertas}
    assert {"grounding", "alcance", "contexto", "referencia", "cifra"} <= tipos
    assert not any("blockchain" in r.descripcion for r in dt.requerimientos)   # excluido
    assert any("blockchain" in p for p in dt.por_confirmar)
    assert "SAP ERP" not in dt.alcance.integraciones
    assert dt.contexto.criticidad == "alta"                                   # corregido
    assert dt.sin_cubrir == []                                                # trazabilidad reparada
    assert len(dt.requerimientos) == 14
    assert dt.reglas.valor("estrategia_deploy") == "blue_green"
    assert "WAF con reglas OWASP Top 10 delante de toda URL pública" in dt.reglas.lista("seguridad")
    assert 0 < dt.confianza < 100
    assert len(ej.auditoria) == sum(t["intentos"] for t in dt.traza_llm)


def test_rnf_sin_cubrir_van_a_plataforma_transversal_con_alerta():
    """Caso visto con qwen3:4b en CPU: cubrió solo los RF. Los RF faltantes siguen bloqueando."""
    from dtgen.aplicacion.generar_dt import GenerarDisenoTecnico
    from dtgen.dominio.modelos import Componente
    comps = [Componente("API", "backend", "x", ["RF-01"])]
    nuevos, faltan, auto = GenerarDisenoTecnico._transversales(None, comps, ["RF-02", "RNF-01", "RNF-02"])
    assert auto == ["RNF-01", "RNF-02"] and faltan == ["RF-02"]
    assert nuevos[-1].nombre == "Plataforma y controles transversales" and nuevos[-1].cubre == auto
