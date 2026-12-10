"""Entidades del dominio. Python puro: sin frameworks, sin E/S, sin IA."""
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class TipoRequerimiento(str, Enum):
    FUNCIONAL = "funcional"
    NO_FUNCIONAL = "no_funcional"


class EstadoDT(str, Enum):
    EN_REVISION = "en_revision"   # recién generado: un arquitecto debe revisarlo
    APROBADO = "aprobado"         # pasó todas las puertas de calidad; bloqueado para edición


@dataclass(frozen=True)
class Requerimiento:
    id: str
    tipo: str
    descripcion: str
    origen: str = "documento"     # documento | arquitecto


@dataclass
class Alcance:
    actores: list[str] = field(default_factory=list)
    entidades: list[str] = field(default_factory=list)
    integraciones: list[str] = field(default_factory=list)


@dataclass
class Contexto:
    contiene_pii: bool
    datos_financieros: bool
    exposicion: str          # internet | interna
    criticidad: str          # alta | media | baja
    usuarios_concurrentes: int
    justificacion: str = ""


@dataclass(frozen=True)
class DefinicionDecision:
    """Entrada del catálogo: la pregunta y las únicas opciones permitidas."""
    clave: str
    pregunta: str
    opciones: dict[str, str]
    politica: bool = False                 # True: no la decide la IA (estándar corporativo o el documento)
    por_defecto: str | None = None
    senales: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class Decision:
    clave: str
    pregunta: str
    opcion: str
    justificacion: str
    revisada: bool = False        # confirmada por un arquitecto
    origen: str = "ia"            # ia | arquitecto


@dataclass
class Componente:
    nombre: str
    tipo: str
    responsabilidad: str
    cubre: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Regla:
    nombre: str
    si: dict[str, Any]
    agregar: dict[str, list[str]]
    fijar: dict[str, Any]


@dataclass
class ItemRegla:
    valor: Any
    regla: str


@dataclass
class ResultadoReglas:
    listas: dict[str, list[ItemRegla]] = field(default_factory=dict)
    valores: dict[str, ItemRegla] = field(default_factory=dict)
    aplicadas: list[str] = field(default_factory=list)

    def lista(self, categoria: str) -> list[str]:
        return [i.valor for i in self.listas.get(categoria, [])]

    def valor(self, clave: str, defecto: Any = None) -> Any:
        return self.valores[clave].valor if clave in self.valores else defecto


@dataclass
class Alerta:
    tipo: str          # grounding | contexto | referencia | cifra | alcance | trazabilidad
    severidad: str     # alta | media | baja
    mensaje: str
    resuelta: bool = False
    nota: str = ""     # cómo la resolvió el revisor


@dataclass
class Pregunta:
    texto: str
    estado: str = "abierta"   # abierta | respondida | diferida
    respuesta: str = ""


@dataclass
class DisenoTecnico:
    nombre: str
    fecha: str
    resumen: str
    requerimientos: list[Requerimiento]
    alcance: Alcance
    contexto: Contexto
    decisiones: list[Decision]
    componentes: list[Componente]
    reglas: ResultadoReglas
    trazabilidad: dict[str, list[str]]
    sin_cubrir: list[str]
    diagrama: str
    preguntas: list[Pregunta]
    traza_llm: list[dict] = field(default_factory=list)
    alertas: list[Alerta] = field(default_factory=list)
    por_confirmar: list[str] = field(default_factory=list)    # requerimientos sin respaldo en la fuente
    confianza: int = 100                                      # calidad de la generación automática
    estado: str = EstadoDT.EN_REVISION.value
    version: int = 1
    historial: list[dict] = field(default_factory=list)       # {version, fecha, autor, accion}
    infraestructura: dict = field(default_factory=dict)       # plan de infraestructura (ver dominio/infraestructura.py)

    def a_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def desde_dict(d: dict) -> "DisenoTecnico":
        r = d["reglas"]
        reglas = ResultadoReglas(
            listas={k: [ItemRegla(**i) for i in v] for k, v in r["listas"].items()},
            valores={k: ItemRegla(**v) for k, v in r["valores"].items()},
            aplicadas=list(r["aplicadas"]))
        preguntas = [Pregunta(texto=p) if isinstance(p, str) else Pregunta(**p) for p in d.get("preguntas", [])]
        return DisenoTecnico(
            nombre=d["nombre"], fecha=d["fecha"], resumen=d["resumen"],
            requerimientos=[Requerimiento(**x) for x in d["requerimientos"]],
            alcance=Alcance(**d["alcance"]), contexto=Contexto(**d["contexto"]),
            decisiones=[Decision(**x) for x in d["decisiones"]],
            componentes=[Componente(**x) for x in d["componentes"]],
            reglas=reglas, trazabilidad=dict(d["trazabilidad"]), sin_cubrir=list(d["sin_cubrir"]),
            diagrama=d["diagrama"], preguntas=preguntas, traza_llm=list(d.get("traza_llm", [])),
            alertas=[Alerta(**a) for a in d.get("alertas", [])], por_confirmar=list(d.get("por_confirmar", [])),
            confianza=d.get("confianza", 100), estado=d.get("estado", EstadoDT.EN_REVISION.value),
            version=d.get("version", 1), historial=list(d.get("historial", [])),
            infraestructura=dict(d.get("infraestructura", {})))


class EstadoTrabajo(str, Enum):
    PENDIENTE = "pendiente"
    PROCESANDO = "procesando"
    COMPLETADO = "completado"
    ERROR = "error"


@dataclass
class Trabajo:
    """Una solicitud de generación de DT (asíncrona) y el resumen de su resultado."""
    id: str
    nombre: str
    archivo: str
    estado: str = EstadoTrabajo.PENDIENTE.value
    paso: str = ""
    creado: str = ""
    actualizado: str = ""
    error: str = ""
    # Resumen del resultado (para listados y métricas sin abrir el DT)
    estado_dt: str = ""
    version: int = 0
    confianza: int | None = None
    alertas_abiertas: int = 0
    duracion_s: float = 0.0
    llamadas_llm: int = 0
    reintentos_llm: int = 0
