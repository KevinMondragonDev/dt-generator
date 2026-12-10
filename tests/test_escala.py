import json
import logging

import fakeredis
import pytest

from dtgen.adaptadores.salida.cola import ColaRedis
from dtgen.registro import FormatoJSON, id_peticion


@pytest.fixture
def cola(monkeypatch):
    servidor = fakeredis.FakeServer()
    import redis
    monkeypatch.setattr(redis.Redis, "from_url",
                        classmethod(lambda cls, url, **kw: fakeredis.FakeRedis(server=servidor, **kw)))
    return ColaRedis("redis://falso")


def test_cola_redis_entrega_en_orden_y_limpia(cola):
    for i in ("a", "b", "c"):
        cola.encolar(i)
    assert cola.pendientes() == 3
    vistos = []
    cola.consumir(vistos.append, detener=lambda: len(vistos) == 3, nombre="w1")
    assert vistos == ["a", "b", "c"]
    assert cola.pendientes() == 0 and cola.redis.llen("dtgen:procesando:w1") == 0


def test_cola_redis_recupera_huerfanos_de_un_worker_caido(cola):
    cola.encolar("x")

    def explota(_):
        raise SystemExit("worker muerto")  # simula caída abrupta a mitad del trabajo

    cola.redis.lmove(cola.PENDIENTES, "dtgen:procesando:w2", "RIGHT", "LEFT")  # quedó "en proceso"
    assert cola.pendientes() == 0
    vistos = []
    cola.consumir(vistos.append, detener=lambda: bool(vistos), nombre="w2")  # al reiniciar lo recupera
    assert vistos == ["x"]


def test_cola_redis_integrada_con_servicio(ajustes, documento, monkeypatch):
    servidor = fakeredis.FakeServer()
    import redis
    monkeypatch.setattr(redis.Redis, "from_url",
                        classmethod(lambda cls, url, **kw: fakeredis.FakeRedis(server=servidor, **kw)))
    from dtgen.contenedor import construir
    ajustes.cola = "redis"
    c = construir(ajustes)
    t = c.trabajos.solicitar("req.md", documento.encode())
    assert c.cola.pendientes() == 1 and c.trabajos.obtener(t.id).estado == "pendiente"
    c.cola.consumir(c.trabajos.procesar, detener=lambda: c.cola.pendientes() == 0
                    and c.trabajos.obtener(t.id).estado == "completado", nombre="w")
    final = c.trabajos.obtener(t.id)
    assert final.estado == "completado" and final.llamadas_llm > 0 and final.estado_dt == "en_revision"
    # idempotencia: un mensaje duplicado no regenera
    assert c.trabajos.procesar(t.id).version == final.version


def test_logs_json_con_id_de_peticion():
    id_peticion.set("abc123")
    registro = logging.LogRecord("dtgen", logging.INFO, "", 0, "hola %s", ("mundo",), None)
    datos = json.loads(FormatoJSON().format(registro))
    assert datos["msg"] == "hola mundo" and datos["peticion"] == "abc123" and datos["nivel"] == "INFO"
