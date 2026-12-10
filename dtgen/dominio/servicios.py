"""Servicios de dominio: reglas de negocio puras y deterministas."""
import re
from typing import Any

from .modelos import (Alcance, Componente, ItemRegla, Regla, Requerimiento, ResultadoReglas,
                      TipoRequerimiento)
from .texto import similares, tokens


# ---------- Requerimientos ----------
def consolidar_requerimientos(extraidos: list[tuple[str, str]]) -> list[Requerimiento]:
    """Reduce del map-reduce: deduplica y numera (RF-01, RNF-01). La IA nunca asigna IDs."""
    finales: list[Requerimiento] = []
    contador = {TipoRequerimiento.FUNCIONAL.value: 0, TipoRequerimiento.NO_FUNCIONAL.value: 0}
    for tipo, descripcion in extraidos:
        descripcion = descripcion.strip()
        if not descripcion or any(similares(descripcion, f.descripcion) for f in finales):
            continue
        contador[tipo] += 1
        prefijo = "RF" if tipo == TipoRequerimiento.FUNCIONAL.value else "RNF"
        finales.append(Requerimiento(f"{prefijo}-{contador[tipo]:02d}", tipo, descripcion))
    return finales


# ---------- Motor de reglas (policy-as-code) ----------
class MotorReglas:
    """Evalúa reglas declarativas sobre hechos (contexto + decisiones).

    Condiciones: valor exacto, lista (cualquiera de), clave_min / clave_max (numéricos).
    Acciones: 'agregar' (listas sin duplicados) y 'fijar' (la última regla que aplica gana).
    """

    def __init__(self, reglas: list[Regla]):
        self.reglas = reglas

    @staticmethod
    def _coincide(condicion: dict[str, Any], hechos: dict[str, Any]) -> bool:
        for clave, esperado in condicion.items():
            if clave.endswith("_min"):
                if (hechos.get(clave[:-4]) or 0) < esperado:
                    return False
            elif clave.endswith("_max"):
                if (hechos.get(clave[:-4]) or 0) > esperado:
                    return False
            elif isinstance(esperado, list):
                if hechos.get(clave) not in esperado:
                    return False
            elif hechos.get(clave) != esperado:
                return False
        return True

    def evaluar(self, hechos: dict[str, Any]) -> ResultadoReglas:
        r = ResultadoReglas()
        for regla in self.reglas:
            if not self._coincide(regla.si, hechos):
                continue
            r.aplicadas.append(regla.nombre)
            for categoria, items in regla.agregar.items():
                destino = r.listas.setdefault(categoria, [])
                for item in items:
                    if all(x.valor != item for x in destino):
                        destino.append(ItemRegla(item, regla.nombre))
            for clave, valor in regla.fijar.items():
                r.valores[clave] = ItemRegla(valor, regla.nombre)
        return r


# ---------- Trazabilidad ----------
def matriz_trazabilidad(reqs: list[Requerimiento], comps: list[Componente]) -> dict[str, list[str]]:
    return {r.id: [c.nombre for c in comps if r.id in c.cubre] for r in reqs}


def no_cubiertos(reqs: list[Requerimiento], comps: list[Componente]) -> list[str]:
    return [rid for rid, cs in matriz_trazabilidad(reqs, comps).items() if not cs]


# ---------- Diagrama ----------
def diagrama_mermaid(alcance: Alcance, comps: list[Componente]) -> str:
    """Diagrama de contenedores generado por código según el tipo de componente.

    Sin IA: nunca tiene errores de sintaxis. Conexiones por convención:
    actor -> frontend -> backend -> datos/colas/integraciones -> sistemas externos.
    """
    def nid(s: str) -> str:
        return re.sub(r"\W", "_", s)

    def de_tipo(*tipos: str) -> list[Componente]:
        return [c for c in comps if c.tipo in tipos]

    lineas = ["flowchart LR"]
    lineas += [f'  {nid("act_" + a)}(["👤 {a}"])' for a in alcance.actores]
    formas = {"base_datos": '[("{}")]', "cola_mensajes": '[["{}"]]'}
    lineas += [f"  {nid(c.nombre)}" + formas.get(c.tipo, '["{}"]').format(c.nombre) for c in comps]
    lineas += [f'  {nid("ext_" + e)}{{{{"{e}"}}}}' for e in alcance.integraciones]

    fronts = de_tipo("frontend")
    backs = de_tipo("backend")
    procesos = de_tipo("batch", "otro")
    soporte = de_tipo("base_datos", "cola_mensajes")
    integraciones = de_tipo("integracion")
    entrada = fronts or backs[:1]
    for a in alcance.actores:
        if entrada:  # cada actor entra por el frontend más afín (p. ej. Analista -> Backoffice)
            f = max(entrada, key=lambda c: _afinidad(a, c.nombre + " " + c.responsabilidad))
            lineas.append(f"  {nid('act_' + a)} --> {nid(f.nombre)}")
    for f in fronts:
        for b in backs:
            lineas.append(f"  {nid(f.nombre)} --> {nid(b.nombre)}")
    for b in backs:
        for d in soporte + integraciones:
            lineas.append(f"  {nid(b.nombre)} --> {nid(d.nombre)}")
    for p in procesos:
        for d in de_tipo("cola_mensajes"):
            lineas.append(f"  {nid(d.nombre)} --> {nid(p.nombre)}")
    # Cada integración se une al sistema externo con el que comparte más palabras
    for i in integraciones:
        destino = max(alcance.integraciones, key=lambda e: _afinidad(i.nombre + " " + i.responsabilidad, e), default=None)
        if destino:
            lineas.append(f"  {nid(i.nombre)} -.-> {nid('ext_' + destino)}")
    return "\n".join(dict.fromkeys(lineas))


def _afinidad(a: str, b: str) -> int:
    return len(set(tokens(a)) & set(tokens(b)))
