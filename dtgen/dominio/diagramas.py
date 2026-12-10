"""Diagramas del DT como datos puros, generados por código (nunca por la IA: no pueden tener errores).

Una sola fuente para todos los formatos: Mermaid, SVG, PNG, Word y PowerPoint se dibujan a partir de
`Diagrama` y de su `Lienzo` (posiciones calculadas aquí, sin dependencias de dibujo).
"""
import re
from dataclasses import dataclass, field

from .modelos import Alcance, Componente, DisenoTecnico
from .texto import tokens

# formas: actor | servicio | datos | cola | integracion | externo | sistema | ambiente | herramienta
_MERMAID = {"actor": '(["👤 {}"])', "datos": '[("{}")]', "cola": '[["{}"]]', "externo": '{{{{"{}"}}}}',
            "sistema": '[["{}"]]', "ambiente": '(["{}"])'}
_FORMA_TIPO = {"base_datos": "datos", "cola_mensajes": "cola", "integracion": "integracion"}


@dataclass
class Nodo:
    id: str
    etiqueta: str
    columna: int
    forma: str = "servicio"
    detalle: str = ""
    sub: str = ""          # segunda línea visible (p. ej. el CIDR de la subred)


@dataclass
class Arista:
    origen: str
    destino: str
    punteada: bool = False
    etiqueta: str = ""


@dataclass
class Diagrama:
    clave: str
    titulo: str
    columnas: list[str]
    nodos: list[Nodo] = field(default_factory=list)
    aristas: list[Arista] = field(default_factory=list)
    ancho_nodo: float = 170
    alto_nodo: float = 50

    def nodo(self, id_: str) -> Nodo | None:
        return next((n for n in self.nodos if n.id == id_), None)

    def conectar(self, a: str, b: str, punteada: bool = False, etiqueta: str = "") -> None:
        if a != b and self.nodo(a) and self.nodo(b) and \
                not any(x.origen == a and x.destino == b for x in self.aristas):
            self.aristas.append(Arista(a, b, punteada, etiqueta))

    def a_mermaid(self) -> str:
        lineas = ["flowchart LR"]
        for n in self.nodos:
            texto = n.etiqueta.replace('"', "'") + (f"<br/>{n.sub}" if n.sub else "")
            lineas.append(f"  {n.id}" + _MERMAID.get(n.forma, '["{}"]').format(texto))
        for a in self.aristas:
            flecha = "-.->" if a.punteada else "-->"
            if a.etiqueta:
                flecha += f"|{a.etiqueta.replace('|', '/')}|"
            lineas.append(f"  {a.origen} {flecha} {a.destino}")
        return "\n".join(lineas)


def nid(s: str) -> str:
    return re.sub(r"\W", "_", s)


def _afinidad(a: str, b: str) -> int:
    return len(set(tokens(a)) & set(tokens(b)))


# ---------- 1. Componentes (contenedores) ----------
def diagrama_componentes(alcance: Alcance, comps: list[Componente], titulo: str = "Diagrama de componentes") -> Diagrama:
    """Conexiones por convención: actor -> frontend -> backend -> datos/colas/integraciones -> externos."""
    d = Diagrama("componentes", titulo,
                 ["Actores", "Frontend", "Backend y procesos", "Datos y mensajería", "Integraciones", "Sistemas externos"])
    col = {"frontend": 1, "backend": 2, "batch": 2, "otro": 2, "base_datos": 3, "cola_mensajes": 3, "integracion": 4}
    d.nodos += [Nodo(nid("act_" + a), a, 0, "actor") for a in alcance.actores]
    d.nodos += [Nodo(nid(c.nombre), c.nombre, col.get(c.tipo, 2), _FORMA_TIPO.get(c.tipo, "servicio"), c.responsabilidad)
                for c in comps]
    d.nodos += [Nodo(nid("ext_" + e), e, 5, "externo") for e in alcance.integraciones]

    def de_tipo(*tipos: str) -> list[Componente]:
        return [c for c in comps if c.tipo in tipos]

    fronts, backs = de_tipo("frontend"), de_tipo("backend")
    soporte, integraciones = de_tipo("base_datos", "cola_mensajes"), de_tipo("integracion")
    entrada = fronts or backs[:1]
    for a in alcance.actores:  # cada actor entra por el frontend más afín (p. ej. Analista -> Backoffice)
        if entrada:
            f = max(entrada, key=lambda c: _afinidad(a, c.nombre + " " + c.responsabilidad))
            d.conectar(nid("act_" + a), nid(f.nombre))
    for f in fronts:
        for b in backs:
            d.conectar(nid(f.nombre), nid(b.nombre))
    for b in backs:
        for x in soporte + integraciones:
            d.conectar(nid(b.nombre), nid(x.nombre))
    for p in de_tipo("batch", "otro"):
        for q in de_tipo("cola_mensajes"):
            d.conectar(nid(q.nombre), nid(p.nombre))
    for i in integraciones:  # cada integración va al sistema externo con el que comparte más palabras
        destino = max(alcance.integraciones, key=lambda e: _afinidad(i.nombre + " " + i.responsabilidad, e), default=None)
        if destino:
            d.conectar(nid(i.nombre), nid("ext_" + destino), punteada=True)
    return d


# ---------- 2. Contexto (C4 nivel 1) ----------
def diagrama_contexto(dt: DisenoTecnico) -> Diagrama:
    d = Diagrama("contexto", "Diagrama de contexto (C4 nivel 1)", ["Personas", "Solución", "Sistemas externos"])
    sistema = nid("sis_" + dt.nombre)
    d.nodos.append(Nodo(sistema, dt.nombre, 1, "sistema",
                        f"{dt.reglas.valor('plataforma_base', '')}".strip()))
    for a in dt.alcance.actores:
        d.nodos.append(Nodo(nid("act_" + a), a, 0, "actor"))
        d.conectar(nid("act_" + a), sistema, etiqueta="usa")
    for e in dt.alcance.integraciones:
        d.nodos.append(Nodo(nid("ext_" + e), e, 2, "externo"))
        d.conectar(sistema, nid("ext_" + e), punteada=True, etiqueta="integra")
    return d


# ---------- 3. Despliegue (pipeline y ambientes) ----------
def diagrama_despliegue(dt: DisenoTecnico) -> Diagrama:
    ambientes = list(dt.reglas.valor("ambientes", []) or [])
    estrategia = str(dt.reglas.valor("estrategia_deploy", "") or "")
    plataforma = str(dt.reglas.valor("plataforma_base", "") or "")
    titulo = "Despliegue: pipeline y ambientes" + (f" · {plataforma}" if plataforma else "")
    d = Diagrama("despliegue", titulo, ["Código", "Integración continua", "Ambientes"] + [""] * max(0, len(ambientes) - 1))
    d.nodos.append(Nodo("repo", "Repositorio", 0, "herramienta", "control de versiones"))
    pasos = [i.valor for i in dt.reglas.listas.get("deploy", [])]
    d.nodos.append(Nodo("ci", "Pipeline CI/CD", 1, "herramienta", "; ".join(pasos[:3])))
    d.conectar("repo", "ci", etiqueta="push")
    previo = "ci"
    for i, amb in enumerate(ambientes):
        ultimo = i == len(ambientes) - 1
        n = Nodo(nid("amb_" + amb), amb.upper(), 2 + i, "ambiente", plataforma if ultimo else "")
        d.nodos.append(n)
        d.conectar(previo, n.id, etiqueta=(estrategia.replace("_", "-") if ultimo and estrategia else
                                           "build" if previo == "ci" else "promoción"))
        previo = n.id
    return d


# ---------- 4. Infraestructura y red (producción) ----------
def diagrama_infraestructura(dt: DisenoTecnico) -> Diagrama | None:
    plan = dt.infraestructura
    prod = next((a for a in plan.get("ambientes", []) if a["produccion"]), None)
    if not prod:
        return None
    serv = {s["clave"]: s["servicio"] for s in plan["servicios"]}
    zonas = len(prod["zonas"])
    red = {n: [s["cidr"] for s in prod["subredes"] if s["nivel"] == n] for n in ("publica", "aplicacion", "datos")}
    sub = lambda n: (f"{red[n][0]}" + (f" ×{zonas} zonas" if zonas > 1 else "")) if red.get(n) else ""  # noqa: E731
    d = Diagrama("infraestructura", f"Red de producción · {plan['proveedor_nombre']} · {prod['region']} · "
                 f"{plan['red_nombre']} {prod['cidr']}",
                 ["Entrada", "Subred pública", "Subred de aplicación", "Subred de datos", "Servicios privados",
                  "Salida", "Sistemas externos"], ancho_nodo=200, alto_nodo=62)
    internet = dt.contexto.exposicion == "internet"
    d.nodos.append(Nodo("usuarios", "Usuarios (internet)" if internet else "Red corporativa", 0, "actor"))
    computo = next((serv[k] for k in ("kubernetes", "paas", "funciones") if k in serv), "Cómputo")
    d.nodos.append(Nodo("computo", computo, 2, "servicio", sub=sub("aplicacion")))
    if internet:
        if "waf" in serv:
            d.nodos.append(Nodo("waf", serv["waf"], 1, "integracion", sub="borde global"))
        d.nodos.append(Nodo("lb", serv.get("balanceador", "Balanceador"), 1, "integracion", sub=sub("publica")))
        if "waf" in serv:
            d.conectar("usuarios", "waf", etiqueta="443")
            d.conectar("waf", "lb", etiqueta="443")
        else:
            d.conectar("usuarios", "lb", etiqueta="443")
        d.conectar("lb", "computo", etiqueta="443")
    else:
        d.conectar("usuarios", "computo", etiqueta="443")
    for clave, puerto in (("postgresql", "5432"), ("mongodb", "27017"), ("cache", "6379")):
        if clave in serv:
            d.nodos.append(Nodo(clave, serv[clave], 3, "datos", sub=sub("datos")))
            d.conectar("computo", clave, etiqueta=puerto)
    for clave in ("secretos", "mensajeria", "objetos"):
        if clave in serv:
            d.nodos.append(Nodo(clave, serv[clave], 4, "herramienta", sub="endpoint privado"))
            d.conectar("computo", clave, punteada=True)
    for i, c in enumerate(plan.get("conectividad", [])):
        privado = "internet" not in c["via"].lower()
        salida = "enlace" if privado else "nat"
        if not d.nodo(salida):
            d.nodos.append(Nodo(salida, serv.get("enlace_privado" if privado else "nat", c["via"]), 5,
                                "integracion" if privado else "herramienta",
                                sub="red privada" if privado else "lista blanca"))
            d.conectar("computo", salida)
        d.nodos.append(Nodo(nid(f"ext_{i}_{c['sistema']}"), c["sistema"], 6, "externo"))
        d.conectar(salida, nid(f"ext_{i}_{c['sistema']}"), punteada=True, etiqueta="mTLS" if privado else "")
    return d


def diagramas_del_dt(dt: DisenoTecnico) -> list[Diagrama]:
    base = [diagrama_contexto(dt), diagrama_componentes(dt.alcance, dt.componentes), diagrama_despliegue(dt)]
    infra = diagrama_infraestructura(dt)
    return base + ([infra] if infra else [])


# ---------- Distribución (layout) independiente del formato de salida ----------
@dataclass
class Caja:
    x: float
    y: float
    w: float
    h: float


@dataclass
class Lienzo:
    ancho: float
    alto: float
    cajas: dict[str, Caja]
    encabezados: list[tuple[str, float]]  # (texto, x)


def distribuir(d: Diagrama, w: float | None = None, h: float | None = None, gx: float = 64, gy: float = 24,
               margen: float = 20, cabecera: float = 34) -> Lienzo:
    """Columnas compactadas (sin huecos) y nodos de cada columna centrados verticalmente."""
    w, h = w or d.ancho_nodo, h or d.alto_nodo
    usadas = sorted({n.columna for n in d.nodos})
    indice = {c: i for i, c in enumerate(usadas)}
    por_col: dict[int, list[Nodo]] = {c: [n for n in d.nodos if n.columna == c] for c in usadas}
    filas_max = max((len(v) for v in por_col.values()), default=1)
    alto_util = filas_max * h + (filas_max - 1) * gy
    cajas: dict[str, Caja] = {}
    for c, nodos in por_col.items():
        x = margen + indice[c] * (w + gx)
        alto_col = len(nodos) * h + (len(nodos) - 1) * gy
        y0 = margen + cabecera + (alto_util - alto_col) / 2
        for i, n in enumerate(nodos):
            cajas[n.id] = Caja(x, y0 + i * (h + gy), w, h)
    encabezados = [(d.columnas[c] if c < len(d.columnas) else "", margen + indice[c] * (w + gx)) for c in usadas]
    ancho = margen * 2 + len(usadas) * w + max(0, len(usadas) - 1) * gx
    return Lienzo(ancho, margen * 2 + cabecera + alto_util, cajas, encabezados)


def partir(texto: str, max_chars: int = 24, max_lineas: int = 2) -> list[str]:
    """Parte una etiqueta en líneas cortas por palabras; recorta con … si no cabe."""
    lineas, actual = [], ""
    for palabra in texto.split():
        if len(actual) + len(palabra) + (1 if actual else 0) <= max_chars:
            actual = f"{actual} {palabra}".strip()
        else:
            if actual:
                lineas.append(actual)
            actual = palabra[:max_chars]
    if actual:
        lineas.append(actual)
    if len(lineas) > max_lineas:
        lineas = lineas[:max_lineas]
        lineas[-1] = lineas[-1][: max_chars - 1].rstrip() + "…"
    return lineas or [""]
