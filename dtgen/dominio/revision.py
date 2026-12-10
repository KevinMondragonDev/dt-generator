"""Revisión humana y puertas de calidad.

La IA produce un borrador; un DT solo puede APROBARSE cuando todas las puertas pasan.
Así se garantiza que ningún DT sale con fallas conocidas, aunque el modelo se equivoque.
Todas las operaciones son puras (mutan el DT en memoria) y validan sus entradas.
"""
from dataclasses import asdict, dataclass

from .modelos import (Alerta, Componente, Decision, DefinicionDecision, DisenoTecnico, EstadoDT, Pregunta, Regla,
                      Requerimiento)
from .infraestructura import ErrorInfraestructura, planificar
from .servicios import MotorReglas, diagrama_mermaid, matriz_trazabilidad, no_cubiertos

CONTROLES_BASE = ("estrategia_deploy", "ambientes", "rto", "rpo", "plataforma_base")


def editar_infraestructura(dt: DisenoTecnico, infra_cfg: dict, bloque: str | None = None,
                           region: str | None = None, region_dr: str | None = None) -> None:
    """El arquitecto fija el bloque del IPAM y las regiones; el plan se recalcula y se valida."""
    _editable(dt)
    fijados = dict(dt.infraestructura.get("parametros_fijados", {}))
    for clave, valor in (("bloque", bloque), ("region", region), ("region_dr", region_dr)):
        if valor is not None:
            if valor.strip():
                fijados[clave] = valor.strip()
            else:
                fijados.pop(clave, None)
    try:
        plan = planificar(dt, infra_cfg, fijados)
    except ErrorInfraestructura as e:
        raise ErrorRevision(str(e)) from None
    dt.infraestructura = plan
    if bloque:
        for a in dt.alertas:
            if a.tipo == "infraestructura" and not a.resuelta:
                a.resuelta, a.nota = True, f"Bloque {plan['parametros']['bloque']} fijado por arquitectura (IPAM)"


class ErrorRevision(ValueError):
    """Operación de revisión inválida (dato fuera de catálogo, índice inexistente, DT aprobado...)."""


@dataclass
class Puerta:
    clave: str
    nombre: str
    ok: bool
    detalle: str


def evaluar_puertas(dt: DisenoTecnico) -> list[Puerta]:
    sin_cubrir = no_cubiertos(dt.requerimientos, dt.componentes)
    alertas = [a for a in dt.alertas if a.severidad in ("alta", "media") and not a.resuelta]
    decisiones = [d.clave for d in dt.decisiones if not d.revisada]
    preguntas = [p for p in dt.preguntas if p.estado == "abierta"]
    faltantes = [c for c in CONTROLES_BASE if c not in dt.reglas.valores]
    if not dt.infraestructura.get("ambientes"):
        faltantes.append("infraestructura")
    seguridad = dt.reglas.lista("seguridad")
    return [
        Puerta("requerimientos", "Hay requerimientos verificados", bool(dt.requerimientos),
               f"{len(dt.requerimientos)} requerimientos"),
        Puerta("por_confirmar", "Requerimientos dudosos resueltos", not dt.por_confirmar,
               f"{len(dt.por_confirmar)} por confirmar" if dt.por_confirmar else "Ninguno pendiente"),
        Puerta("trazabilidad", "Todo requerimiento tiene componente", not sin_cubrir,
               f"Sin cubrir: {', '.join(sin_cubrir)}" if sin_cubrir else "Cobertura 100%"),
        Puerta("alertas", "Alertas media/alta resueltas", not alertas,
               f"{len(alertas)} sin resolver" if alertas else "Sin alertas abiertas"),
        Puerta("decisiones", "Decisiones revisadas por arquitectura", not decisiones,
               f"Pendientes: {', '.join(decisiones)}" if decisiones else "Todas confirmadas"),
        Puerta("preguntas", "Preguntas abiertas respondidas o diferidas", not preguntas,
               f"{len(preguntas)} abiertas" if preguntas else "Sin preguntas abiertas"),
        Puerta("controles", "Seguridad, plataforma y deploy definidos", bool(seguridad) and not faltantes,
               f"Faltan: {', '.join(faltantes)}" if faltantes else f"{len(seguridad)} controles de seguridad"),
    ]


def puede_aprobar(dt: DisenoTecnico) -> bool:
    return all(p.ok for p in evaluar_puertas(dt))


def recalcular(dt: DisenoTecnico, reglas: list[Regla], infra_cfg: dict | None = None) -> None:
    """Recalcula todo lo derivado (sin IA): reglas, infraestructura, trazabilidad y diagrama."""
    hechos = {**asdict(dt.contexto), **{d.clave: d.opcion for d in dt.decisiones}}
    dt.reglas = MotorReglas(reglas).evaluar(hechos)
    if infra_cfg:
        fijados = dict(dt.infraestructura.get("parametros_fijados", {}))
        proveedor = next((d.opcion for d in dt.decisiones if d.clave == "proveedor_nube"), None)
        if dt.infraestructura.get("proveedor") not in (None, proveedor):  # las regiones son propias de cada nube
            fijados.pop("region", None)
            fijados.pop("region_dr", None)
        dt.infraestructura = {**dt.infraestructura, "parametros_fijados": fijados}
        try:
            dt.infraestructura = planificar(dt, infra_cfg, fijados)
        except ErrorInfraestructura:  # p. ej. el bloque fijado ya no alcanza para los ambientes nuevos
            dt.infraestructura = planificar(dt, infra_cfg, {k: v for k, v in
                                                            dt.infraestructura.get("parametros_fijados", {}).items()
                                                            if k != "bloque"})
            dt.alertas.append(Alerta("infraestructura", "alta", "El bloque de red fijado no alcanza para los "
                                     "ambientes actuales: se propuso otro; fija uno nuevo desde el IPAM"))
    dt.trazabilidad = matriz_trazabilidad(dt.requerimientos, dt.componentes)
    dt.sin_cubrir = no_cubiertos(dt.requerimientos, dt.componentes)
    dt.diagrama = diagrama_mermaid(dt.alcance, dt.componentes)
    if not dt.sin_cubrir:  # la alerta de trazabilidad se cierra sola cuando la cobertura es total
        for a in dt.alertas:
            if a.tipo == "trazabilidad" and not a.resuelta:
                a.resuelta, a.nota = True, "Resuelta automáticamente: cobertura 100%"


# ---------- operaciones de revisión ----------
def _editable(dt: DisenoTecnico) -> None:
    if dt.estado == EstadoDT.APROBADO.value:
        raise ErrorRevision("El DT está aprobado; reábrelo para editarlo")


def _indice(lista: list, i: int, que: str):
    if not 0 <= i < len(lista):
        raise ErrorRevision(f"{que} inexistente: {i}")
    return lista[i]


def cambiar_decision(dt: DisenoTecnico, catalogo: list[DefinicionDecision], clave: str,
                     opcion: str, justificacion: str) -> Decision:
    _editable(dt)
    definicion = next((d for d in catalogo if d.clave == clave), None)
    if not definicion:
        raise ErrorRevision(f"Decisión desconocida: {clave}")
    if opcion not in definicion.opciones:
        raise ErrorRevision(f"Opción no permitida para {clave}: {opcion}")
    if not justificacion.strip():
        raise ErrorRevision("La justificación es obligatoria")
    dec = next((d for d in dt.decisiones if d.clave == clave), None)
    if dec is None:
        dec = Decision(clave, definicion.pregunta, opcion, justificacion)
        dt.decisiones.append(dec)
    dec.opcion, dec.justificacion, dec.revisada, dec.origen = opcion, justificacion.strip(), True, "arquitecto"
    return dec


def confirmar_decision(dt: DisenoTecnico, clave: str) -> Decision:
    _editable(dt)
    dec = next((d for d in dt.decisiones if d.clave == clave), None)
    if not dec:
        raise ErrorRevision(f"Decisión desconocida: {clave}")
    dec.revisada = True
    return dec


_ENUMS_CONTEXTO = {"exposicion": ("internet", "interna"), "criticidad": ("alta", "media", "baja")}


def editar_contexto(dt: DisenoTecnico, cambios: dict) -> None:
    _editable(dt)
    for campo, valor in cambios.items():
        if campo in ("contiene_pii", "datos_financieros"):
            if not isinstance(valor, bool):
                raise ErrorRevision(f"{campo} debe ser verdadero/falso")
        elif campo in _ENUMS_CONTEXTO:
            if valor not in _ENUMS_CONTEXTO[campo]:
                raise ErrorRevision(f"{campo} debe ser uno de {_ENUMS_CONTEXTO[campo]}")
        elif campo == "usuarios_concurrentes":
            if not isinstance(valor, int) or valor < 0:
                raise ErrorRevision("usuarios_concurrentes debe ser un entero >= 0")
        else:
            raise ErrorRevision(f"Campo de contexto no editable: {campo}")
        setattr(dt.contexto, campo, valor)


def resolver_alerta(dt: DisenoTecnico, indice: int, nota: str) -> None:
    _editable(dt)
    alerta = _indice(dt.alertas, indice, "Alerta")
    if not nota.strip():
        raise ErrorRevision("Explica cómo se resolvió la alerta")
    alerta.resuelta, alerta.nota = True, nota.strip()


def _siguiente_id(dt: DisenoTecnico, tipo: str) -> str:
    prefijo = "RF" if tipo == "funcional" else "RNF"
    usados = [int(r.id.split("-")[1]) for r in dt.requerimientos if r.id.startswith(prefijo + "-")]
    return f"{prefijo}-{max(usados, default=0) + 1:02d}"


def _validar_componentes(dt: DisenoTecnico, nombres: list[str]) -> list[Componente]:
    comps = [c for c in dt.componentes if c.nombre in nombres]
    if len(comps) != len(set(nombres)) or not comps:
        raise ErrorRevision("Indica uno o más componentes existentes")
    return comps


def resolver_por_confirmar(dt: DisenoTecnico, indice: int, accion: str, tipo: str = "funcional",
                           componentes: list[str] | None = None) -> Requerimiento | None:
    """incluir: lo agrega como requerimiento (origen arquitecto) cubierto por componentes; descartar: lo elimina."""
    _editable(dt)
    texto = _indice(dt.por_confirmar, indice, "Requerimiento por confirmar")
    if accion == "descartar":
        dt.por_confirmar.pop(indice)
        return None
    if accion != "incluir":
        raise ErrorRevision("Acción debe ser 'incluir' o 'descartar'")
    if tipo not in ("funcional", "no_funcional"):
        raise ErrorRevision("Tipo inválido")
    comps = _validar_componentes(dt, componentes or [])
    req = Requerimiento(_siguiente_id(dt, tipo), tipo, texto, origen="arquitecto")
    dt.requerimientos.append(req)
    for c in comps:
        c.cubre.append(req.id)
    dt.por_confirmar.pop(indice)
    return req


def asignar_cobertura(dt: DisenoTecnico, id_req: str, componentes: list[str]) -> None:
    _editable(dt)
    if id_req not in {r.id for r in dt.requerimientos}:
        raise ErrorRevision(f"Requerimiento inexistente: {id_req}")
    elegidos = {c.nombre for c in _validar_componentes(dt, componentes)}
    for c in dt.componentes:
        if c.nombre in elegidos and id_req not in c.cubre:
            c.cubre.append(id_req)
        elif c.nombre not in elegidos and id_req in c.cubre:
            c.cubre.remove(id_req)


def responder_pregunta(dt: DisenoTecnico, indice: int, respuesta: str, diferir: bool = False) -> Pregunta:
    _editable(dt)
    p = _indice(dt.preguntas, indice, "Pregunta")
    if diferir:
        p.estado, p.respuesta = "diferida", respuesta.strip()
    else:
        if not respuesta.strip():
            raise ErrorRevision("La respuesta no puede estar vacía (o difiere la pregunta)")
        p.estado, p.respuesta = "respondida", respuesta.strip()
    return p


def aprobar(dt: DisenoTecnico) -> None:
    _editable(dt)
    fallidas = [p for p in evaluar_puertas(dt) if not p.ok]
    if fallidas:
        raise ErrorRevision("No se puede aprobar: " + "; ".join(f"{p.nombre} ({p.detalle})" for p in fallidas))
    dt.estado = EstadoDT.APROBADO.value


def reabrir(dt: DisenoTecnico) -> None:
    if dt.estado != EstadoDT.APROBADO.value:
        raise ErrorRevision("Solo se puede reabrir un DT aprobado")
    dt.estado = EstadoDT.EN_REVISION.value


def datos_aprobacion(dt: DisenoTecnico) -> dict | None:
    """Quién aprobó, cuándo y en qué versión (la última aprobación vigente), o None si no está aprobado."""
    if dt.estado != EstadoDT.APROBADO.value:
        return None
    for h in reversed(dt.historial):
        if "APROBADO" in str(h.get("accion", "")).upper():
            return {"autor": h.get("autor", "—"), "fecha": h.get("fecha", ""), "version": h.get("version", dt.version)}
    return {"autor": "—", "fecha": "", "version": dt.version}
