"""Servicios de dominio: reglas de negocio puras y deterministas."""
import re
from typing import Any

from .modelos import (Alcance, Alerta, Componente, Decision, DefinicionDecision, ItemRegla, Regla,
                      Requerimiento, ResultadoReglas, TipoRequerimiento)
from .diagramas import diagrama_componentes
from .texto import similares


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
    """Diagrama de componentes en Mermaid, generado por código (ver dominio/diagramas.py)."""
    return diagrama_componentes(alcance, comps).a_mermaid()

def _afinidad(a: str, b: str) -> int:
    return len(set(tokens(a)) & set(tokens(b)))


# ---------- Decisiones de política (no las toma la IA) ----------
def decidir_por_politica(definicion: DefinicionDecision, documento: str) -> tuple[Decision, Alerta | None]:
    """Usa lo que el documento indique explícitamente (señales); si no dice nada, el estándar corporativo.

    Queda sin revisar: un arquitecto debe confirmarla (puerta de calidad "decisiones").
    """
    texto = _sin_tildes(documento)
    encontradas = [op for op, senales in definicion.senales.items()
                   if any(re.search(rf"(?<![a-z0-9]){re.escape(_sin_tildes(s))}(?![a-z0-9])", texto) for s in senales)]
    defecto = definicion.por_defecto or next(iter(definicion.opciones))

    def nueva(op: str, justificacion: str) -> Decision:
        return Decision(definicion.clave, definicion.pregunta, op, justificacion, origen="politica")

    if len(encontradas) == 1:
        op = encontradas[0]
        return nueva(op, f"El documento lo indica explícitamente ({op}). {definicion.opciones.get(op, '')}"), None
    if encontradas:
        op = defecto if defecto in encontradas else encontradas[0]
        return (nueva(op, f"El documento menciona varias opciones ({', '.join(encontradas)}); se propone {op}."),
                Alerta("politica", "media", f"'{definicion.clave}': el documento menciona {', '.join(encontradas)}; "
                                            f"confirma cuál aplica"))
    return nueva(defecto, f"Estándar corporativo: {definicion.opciones.get(defecto, defecto)} "
                          "El documento no indica otra opción."), None


def _sin_tildes(s: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
