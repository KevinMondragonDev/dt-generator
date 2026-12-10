"""Caso de uso de revisión: el arquitecto corrige y aprueba el DT.

Cada operación: carga el DT -> verifica la versión (bloqueo optimista) -> aplica la operación
de dominio -> recalcula lo derivado (reglas, trazabilidad, diagrama; sin IA) -> guarda una nueva
versión con historial y conserva la anterior.
"""
import threading
from dataclasses import dataclass
from typing import Callable

from dtgen.dominio import revision as R
from dtgen.dominio.modelos import DisenoTecnico

from .puertos import RepositorioConocimiento
from .servicio_trabajos import AlmacenDT, ahora


class ErrorConflicto(RuntimeError):
    """Otra persona modificó el DT: recargar y reintentar."""


class NoEncontrado(LookupError):
    pass


@dataclass
class VistaDT:
    dt: DisenoTecnico
    puertas: list[R.Puerta]

    @property
    def aprobable(self) -> bool:
        return all(p.ok for p in self.puertas)


class ServicioRevision:
    def __init__(self, almacen: AlmacenDT, conocimiento: RepositorioConocimiento):
        self.almacen, self.conocimiento = almacen, conocimiento
        self._locks: dict[str, threading.Lock] = {}
        self._lock_global = threading.Lock()

    def ver(self, id_trabajo: str) -> VistaDT:
        dt = self._cargar(id_trabajo)
        return VistaDT(dt, R.evaluar_puertas(dt))

    def catalogo(self):
        return self.conocimiento.catalogo()

    # ---------- operaciones ----------
    def cambiar_decision(self, id_trabajo, version, autor, clave, opcion, justificacion):
        return self._aplicar(id_trabajo, version, autor, f"Decisión '{clave}' → {opcion}",
                             lambda dt: R.cambiar_decision(dt, self.conocimiento.catalogo(), clave, opcion, justificacion))

    def confirmar_decision(self, id_trabajo, version, autor, clave):
        return self._aplicar(id_trabajo, version, autor, f"Decisión '{clave}' confirmada",
                             lambda dt: R.confirmar_decision(dt, clave))

    def confirmar_todas(self, id_trabajo, version, autor):
        def op(dt):
            for d in dt.decisiones:
                R.confirmar_decision(dt, d.clave)
        return self._aplicar(id_trabajo, version, autor, "Todas las decisiones confirmadas", op)

    def editar_contexto(self, id_trabajo, version, autor, cambios: dict):
        return self._aplicar(id_trabajo, version, autor, f"Contexto editado: {', '.join(cambios)}",
                             lambda dt: R.editar_contexto(dt, cambios))

    def resolver_alerta(self, id_trabajo, version, autor, indice, nota):
        return self._aplicar(id_trabajo, version, autor, f"Alerta #{indice + 1} resuelta",
                             lambda dt: R.resolver_alerta(dt, indice, nota))

    def resolver_por_confirmar(self, id_trabajo, version, autor, indice, accion, tipo, componentes):
        return self._aplicar(id_trabajo, version, autor, f"Requerimiento dudoso #{indice + 1}: {accion}",
                             lambda dt: R.resolver_por_confirmar(dt, indice, accion, tipo, componentes))

    def asignar_cobertura(self, id_trabajo, version, autor, id_req, componentes):
        return self._aplicar(id_trabajo, version, autor, f"Cobertura de {id_req}: {', '.join(componentes)}",
                             lambda dt: R.asignar_cobertura(dt, id_req, componentes))

    def responder_pregunta(self, id_trabajo, version, autor, indice, respuesta, diferir):
        return self._aplicar(id_trabajo, version, autor,
                             f"Pregunta #{indice + 1} {'diferida' if diferir else 'respondida'}",
                             lambda dt: R.responder_pregunta(dt, indice, respuesta, diferir))

    def _infra(self) -> dict:
        return self.conocimiento.infraestructura() if hasattr(self.conocimiento, "infraestructura") else {}

    def editar_infraestructura(self, id_trabajo, version, autor, bloque=None, region=None, region_dr=None):
        cambios = ", ".join(f"{k}={v}" for k, v in (("bloque", bloque), ("región", region), ("región DR", region_dr)) if v)
        return self._aplicar(id_trabajo, version, autor, f"Infraestructura: {cambios or 'sin cambios'}",
                             lambda dt: R.editar_infraestructura(dt, self._infra(), bloque, region, region_dr))

    def aprobar(self, id_trabajo, version, autor):
        return self._aplicar(id_trabajo, version, autor, "DT APROBADO", R.aprobar)

    def reabrir(self, id_trabajo, version, autor):
        return self._aplicar(id_trabajo, version, autor, "DT reabierto para edición", R.reabrir)

    # ---------- infraestructura del caso de uso ----------
    def _cargar(self, id_trabajo: str) -> DisenoTecnico:
        dt = self.almacen.cargar(id_trabajo)
        if not dt:
            raise NoEncontrado(id_trabajo)
        return dt

    def _lock(self, id_trabajo: str) -> threading.Lock:
        with self._lock_global:
            return self._locks.setdefault(id_trabajo, threading.Lock())

    def _aplicar(self, id_trabajo: str, version: int, autor: str, accion: str,
                 operacion: Callable[[DisenoTecnico], object]) -> VistaDT:
        autor = (autor or "anónimo").strip()[:80]
        with self._lock(id_trabajo):
            dt = self._cargar(id_trabajo)
            if version != dt.version:
                raise ErrorConflicto(f"El DT cambió (versión actual {dt.version}, enviada {version}). Recarga.")
            operacion(dt)
            R.recalcular(dt, self.conocimiento.reglas(), self._infra())
            dt.version += 1
            dt.historial.append({"version": dt.version, "fecha": ahora(), "autor": autor, "accion": accion})
            t = self.almacen.repo.obtener(id_trabajo)
            self.almacen.guardar(t, dt)
            return VistaDT(dt, R.evaluar_puertas(dt))
