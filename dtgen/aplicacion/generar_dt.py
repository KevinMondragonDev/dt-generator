"""Caso de uso: generar un Diseño Técnico a partir de un documento de requerimientos.

Pipeline de microtareas pensado para modelos pequeños (3–8B):
  1. Extracción map-reduce con cita textual       (LLM)  -> grounding contra el fragmento
  2. Clasificación del contexto                   (LLM)  -> corrección conservadora por señales
  3. Decisiones contra catálogo + RAG estándares  (LLM)  -> enum cerrado + IDs citados válidos
  4. Reglas de seguridad/plataforma/deploy        (código, sin LLM)
  5. Componentes + verificación de trazabilidad   (LLM + código con reintento)
  6. Preguntas abiertas y resumen ejecutivo       (LLM)  -> cifras contrastadas con la fuente
  7. Diagrama, matriz e índice de confianza       (código, sin LLM)
"""
import json
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Callable

from dtgen.dominio.modelos import Alcance, Componente, Contexto, Decision, DisenoTecnico, Pregunta, Requerimiento
from dtgen.dominio.infraestructura import planificar as planificar_infraestructura
from dtgen.dominio.servicios import (decidir_por_politica, MotorReglas, consolidar_requerimientos, diagrama_mermaid,
                                     matriz_trazabilidad, no_cubiertos)
from dtgen.dominio.texto import fragmentar, unicos
from dtgen.dominio.verificacion import (Alerta, cifras_no_respaldadas, cita_respaldada, corregir_contexto,
                                        cobertura, ids_citados, indice_confianza,
                                        es_normativa, requerimiento_respaldado)

from . import esquemas as E
from .puertos import ModeloChat, Recuperador, RepositorioConocimiento
from .salida_estructurada import SalidaEstructurada

SISTEMA = ("Eres un analista de arquitectura de software. Respondes en español, solo con JSON "
           "que cumpla el esquema. Usa ÚNICAMENTE información presente en el texto; si algo no "
           "está, no lo inventes.")

Progreso = Callable[[str], None]


@dataclass
class ConfigGeneracion:
    modelos: dict[str, str] = field(default_factory=lambda: {"extraccion": "qwen3:4b",
                                                             "decision": "qwen3:4b",
                                                             "redaccion": "qwen3:4b"})
    reintentos: int = 3
    chunk_chars: int = 1500
    rag_top_k: int = 3
    rondas_trazabilidad: int = 2


@dataclass
class Ejecucion:
    """Estado de una ejecución: el DT y la auditoría completa de llamadas al LLM."""
    dt: DisenoTecnico
    auditoria: list[dict]


class GenerarDisenoTecnico:
    def __init__(self, chat: ModeloChat, conocimiento: RepositorioConocimiento,
                 recuperador: Recuperador, config: ConfigGeneracion):
        self.chat = chat
        self.conocimiento = conocimiento
        self.recuperador = recuperador
        self.config = config
        self._preparado = False

    def preparar(self) -> int:
        """Indexa los estándares de la organización en el RAG. Idempotente."""
        fragmentos = fragmentar(self.conocimiento.estandares(), 800)
        self.recuperador.indexar(fragmentos)
        self._preparado = True
        return len(fragmentos)

    def ejecutar(self, nombre: str, documento: str, progreso: Progreso = lambda _: None) -> DisenoTecnico:
        return self.ejecutar_con_auditoria(nombre, documento, progreso).dt

    def ejecutar_con_auditoria(self, nombre: str, documento: str,
                               progreso: Progreso = lambda _: None) -> Ejecucion:
        if not self._preparado:
            self.preparar()
        llm = SalidaEstructurada(self.chat, self.config.modelos, self.config.reintentos)
        alertas: list[Alerta] = []

        progreso("1/6 Extrayendo requerimientos")
        reqs, alcance, por_confirmar = self._extraer(llm, documento, alertas)
        if not reqs:
            raise ValueError("No se encontraron requerimientos respaldados por el documento")

        progreso("2/6 Clasificando contexto")
        ctx, correcciones = corregir_contexto(self._clasificar(llm, reqs), documento)
        alertas += correcciones

        progreso("3/6 Tomando decisiones de arquitectura")
        decisiones = self._decidir(llm, reqs, ctx, alertas, documento)

        hechos = {**asdict(ctx), **{d.clave: d.opcion for d in decisiones}}
        reglas = MotorReglas(self.conocimiento.reglas()).evaluar(hechos)

        progreso("4/6 Diseñando componentes y verificando trazabilidad")
        comps, sin_cubrir = self._componentes(llm, reqs, alcance, decisiones)
        comps, sin_cubrir, auto = self._transversales(reqs, comps, sin_cubrir)
        if auto:
            alertas.append(Alerta("trazabilidad_auto", "media",
                                  f"{', '.join(auto)} se asignaron automáticamente a «Plataforma y controles transversales»; "
                                  "confirma o reasigna su cobertura"))
        if sin_cubrir:
            alertas.append(Alerta("trazabilidad", "alta", f"Requerimientos sin componente: {', '.join(sin_cubrir)}"))

        progreso("5/6 Detectando preguntas abiertas")
        preguntas = self._preguntas(llm, reqs, ctx)
        for p in preguntas:
            if cifras := cifras_no_respaldadas(p, documento):
                alertas.append(Alerta("cifra", "baja", f"Una pregunta menciona cifras que no están en el documento ({", ".join(cifras)}): «{p}»"))

        progreso("6/6 Redactando resumen ejecutivo")
        resumen = self._resumen(llm, nombre, reqs, ctx, decisiones)
        if cifras := cifras_no_respaldadas(resumen, documento):
            alertas.append(Alerta("cifra", "media", f"El resumen menciona cifras que no están en el documento: {', '.join(cifras)}"))

        dt = DisenoTecnico(
            nombre=nombre, fecha=date.today().isoformat(), resumen=resumen,
            requerimientos=reqs, alcance=alcance, contexto=ctx, decisiones=decisiones,
            componentes=comps, reglas=reglas, trazabilidad=matriz_trazabilidad(reqs, comps),
            sin_cubrir=sin_cubrir, diagrama=diagrama_mermaid(alcance, comps),
            preguntas=[Pregunta(p) for p in preguntas], traza_llm=llm.traza, alertas=alertas,
            por_confirmar=por_confirmar, confianza=indice_confianza(alertas))
        self._infraestructura(dt)
        return Ejecucion(dt, llm.auditoria)

    def _infraestructura(self, dt: DisenoTecnico) -> None:
        """Plan de infraestructura determinista (sin IA) y alerta para confirmar la red en el IPAM."""
        cfg = self.conocimiento.infraestructura() if hasattr(self.conocimiento, "infraestructura") else {}
        dt.infraestructura = planificar_infraestructura(dt, cfg)
        if dt.infraestructura:
            dt.alertas.append(Alerta(
                "infraestructura", "media",
                f"Bloque de red propuesto {dt.infraestructura['parametros']['bloque']} (derivado del nombre): "
                "confírmalo o cámbialo por el asignado en el IPAM corporativo para evitar solapamientos"))

    # ---------- pasos ----------
    def _extraer(self, llm, documento: str, alertas: list[Alerta]):
        extraidos, por_confirmar = [], []
        actores, entidades, integraciones = [], [], []
        for i, frag in enumerate(fragmentar(documento, self.config.chunk_chars)):
            r = llm.generar(
                f"extraer:{i}", "extraccion", SISTEMA,
                "Extrae del fragmento los requerimientos (funcionales = lo que el sistema hace; "
                "no funcionales = rendimiento, disponibilidad, seguridad, cumplimiento, volumen), "
                "actores, entidades e integraciones externas. En 'cita' copia TEXTUALMENTE la frase "
                "del fragmento que lo respalda.\n"
                'Ejemplo: {"tipo":"funcional","descripcion":"El sistema debe permitir al cliente '
                'descargar su estado de cuenta","cita":"el cliente podrá descargar su estado de cuenta"}\n\n'
                "FRAGMENTO:\n" + frag,
                E.Extraccion)
            for x in r.requerimientos:
                # Grounding: la cita debe existir en el fragmento y la descripción parecerse a ella
                if requerimiento_respaldado(x.descripcion, x.cita, frag):
                    extraidos.append((x.tipo, x.descripcion))
                else:
                    por_confirmar.append(x.descripcion)
                    alertas.append(Alerta("grounding", "media",
                                          f"Requerimiento sin respaldo en el texto, excluido del diseño: «{x.descripcion}»"))
            actores += r.actores
            entidades += r.entidades
            integraciones += r.integraciones_externas

        def respaldados(items: list[str], tipo: str) -> list[str]:
            ok = []
            for it in unicos(items):
                if cobertura(it, documento) >= 0.5:
                    ok.append(it)
                else:
                    alertas.append(Alerta("alcance", "baja", f"{tipo} «{it}» no aparece en el documento; se descartó"))
            return ok

        sistemas = []
        for it in respaldados(integraciones, "Integración"):
            if es_normativa(it):  # una ley o norma no es un sistema con el que integrarse
                alertas.append(Alerta("alcance", "baja", f"«{it}» es una normativa, no un sistema externo: "
                                      "se quitó de las integraciones (la cubren los controles de seguridad)"))
            else:
                sistemas.append(it)
        alcance = Alcance(respaldados(actores, "Actor"), respaldados(entidades, "Entidad"), sistemas)
        return consolidar_requerimientos(extraidos), alcance, unicos(por_confirmar)

    def _clasificar(self, llm, reqs) -> Contexto:
        r = llm.generar("contexto", "decision", SISTEMA,
                        "Clasifica la solución descrita por estos requerimientos.\n\n" + _listar(reqs),
                        E.ContextoDTO)
        return Contexto(**r.model_dump())

    def _decidir(self, llm, reqs, ctx: Contexto, alertas: list[Alerta], documento: str = "") -> list[Decision]:
        validos = {r.id for r in reqs}
        decisiones = []
        for d in self.conocimiento.catalogo():
            if d.politica:  # p. ej. proveedor de nube: estándar corporativo o lo que diga el documento, no la IA
                decision, alerta = decidir_por_politica(d, documento)
                decisiones.append(decision)
                alertas += [alerta] if alerta else []
                continue
            opciones = "\n".join(f"- {k}: {v}" for k, v in d.opciones.items())
            estandares = "\n---\n".join(self.recuperador.buscar(f"{d.pregunta}\n{opciones}", self.config.rag_top_k))
            r = llm.generar(
                f"decision:{d.clave}", "decision", SISTEMA,
                f"PREGUNTA: {d.pregunta}\n\nOPCIONES PERMITIDAS:\n{opciones}\n\n"
                f"ESTÁNDARES DE LA ORGANIZACIÓN:\n{estandares or '(ninguno)'}\n\n"
                f"CONTEXTO: {json.dumps(asdict(ctx), ensure_ascii=False)}\n\n{_listar(reqs)}\n\n"
                "Elige UNA opción y justifica citando IDs de requerimientos de la lista.",
                E.esquema_decision(list(d.opciones)))
            if invalidos := [i for i in ids_citados(r.justificacion) if i not in validos]:
                alertas.append(Alerta("referencia", "media",
                                      f"La decisión '{d.clave}' cita requerimientos inexistentes: {', '.join(invalidos)}"))
            elif not ids_citados(r.justificacion):
                alertas.append(Alerta("referencia", "baja", f"La decisión '{d.clave}' no cita requerimientos"))
            decisiones.append(Decision(d.clave, d.pregunta, r.opcion, r.justificacion))
        return decisiones

    def _componentes(self, llm, reqs, alcance: Alcance, decisiones) -> tuple[list[Componente], list[str]]:
        esquema = E.esquema_componentes([r.id for r in reqs])
        base = ("Propón los componentes de la solución (máximo 10). Cada requerimiento debe quedar "
                "cubierto por al menos un componente en 'cubre'. Usa un componente tipo 'integracion' "
                "por cada sistema externo. Los requerimientos no funcionales (RNF: disponibilidad, rendimiento, "
                "seguridad, cumplimiento) también deben quedar en 'cubre' de los componentes que los atienden "
                "(gateway, base de datos, plataforma, etc.).\n\n"
                f"DECISIONES: {json.dumps({d.clave: d.opcion for d in decisiones})}\n"
                f"INTEGRACIONES EXTERNAS: {', '.join(alcance.integraciones) or 'ninguna'}\n\n{_listar(reqs)}")
        prompt, comps, faltan = base, [], []
        for ronda in range(1, self.config.rondas_trazabilidad + 1):
            r = llm.generar(f"componentes:{ronda}", "decision", SISTEMA, prompt, esquema)
            comps = [Componente(c.nombre, c.tipo, c.responsabilidad, list(dict.fromkeys(c.cubre)))
                     for c in r.componentes]
            faltan = no_cubiertos(reqs, comps)
            if not faltan:
                break
            # Verificación en código -> retroalimentación concreta al modelo
            detalle = "\n".join(f"{x.id}: {x.descripcion}" for x in reqs if x.id in faltan)
            prompt = (f"{base}\n\nPROPUESTA ANTERIOR:\n{json.dumps([asdict(c) for c in comps], ensure_ascii=False)}\n\n"
                      f"Estos requerimientos NO quedaron cubiertos:\n{detalle}\n"
                      "Devuelve la lista COMPLETA corregida, asignándolos a un componente existente o nuevo.")
        return comps, faltan

    @staticmethod
    def _transversales(reqs, comps, faltan) -> tuple[list[Componente], list[str], list[str]]:
        """Respaldo determinista: los RNF que el modelo dejó sin cubrir son atributos de calidad que
        atienden la plataforma y los controles (sección Seguridad/Plataforma). Se asignan a un componente
        explícito y la asignación queda como alerta media: una persona debe confirmarla antes de aprobar."""
        rnf = [x for x in faltan if x.startswith("RNF-")]
        if not rnf:
            return comps, faltan, []
        nombre = "Plataforma y controles transversales"
        existente = next((c for c in comps if c.nombre == nombre), None)
        if existente:
            existente.cubre = list(dict.fromkeys(existente.cubre + rnf))
        else:
            comps = comps + [Componente(nombre, "otro", "Atributos de calidad atendidos por la plataforma, "
                                        "seguridad, deploy y observabilidad definidos por reglas", rnf)]
        return comps, [x for x in faltan if x not in rnf], rnf

    def _preguntas(self, llm, reqs, ctx) -> list[str]:
        r = llm.generar("preguntas", "redaccion", SISTEMA,
                        "Lista las dudas concretas que un arquitecto debe aclarar con negocio antes de "
                        "construir (volúmenes, reglas no definidas, detalle de integraciones, retención de "
                        f"datos, etc.).\n\nCONTEXTO: {json.dumps(asdict(ctx), ensure_ascii=False)}\n\n{_listar(reqs)}",
                        E.Preguntas)
        return unicos(r.preguntas)[:8]

    def _resumen(self, llm, nombre, reqs, ctx, decisiones) -> str:
        return llm.generar("resumen", "redaccion", SISTEMA,
                           f"Redacta el resumen ejecutivo del diseño técnico de '{nombre}'. No agregues "
                           "cifras que no aparezcan en los requerimientos.\n"
                           f"CONTEXTO: {json.dumps(asdict(ctx), ensure_ascii=False)}\n"
                           f"DECISIONES: {json.dumps({d.clave: d.opcion for d in decisiones})}\n\n{_listar(reqs)}",
                           E.Resumen).resumen


def _listar(reqs: list[Requerimiento]) -> str:
    return "REQUERIMIENTOS:\n" + "\n".join(f"{r.id}: {r.descripcion}" for r in reqs)
