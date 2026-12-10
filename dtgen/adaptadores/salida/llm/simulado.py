"""LLM simulado (demo y pruebas, sin modelo real).

Imita a un modelo pequeño que se equivoca y alucina a propósito, para demostrar las defensas:
  - valor fuera del enum (criticidad "muy_alta")       -> reintento por validación de esquema
  - criticidad subestimada ("media" con 24x7)          -> corrección conservadora del contexto
  - requerimiento inventado (blockchain)               -> grounding: excluido del diseño
  - integración inexistente (SAP ERP)                  -> grounding: descartada del alcance
  - justificación que cita RF-15 (no existe)           -> alerta de referencia
  - primera propuesta sin cubrir RNF-04                -> verificación de trazabilidad
  - cifra inventada en el resumen (99.95%)             -> alerta de cifra
Las respuestas corresponden al ejemplo `ejemplos/portal_creditos.md`.
"""
import json
import re
import unicodedata

_REQS = [  # (tipo, descripción, cita textual del documento)
    ("funcional", "El sistema debe permitir al cliente registrarse con correo, documento de identidad y teléfono", "El cliente se registra con su correo, número de documento de identidad y teléfono"),
    ("funcional", "El sistema debe permitir llenar una solicitud de crédito con ingresos, empleador y monto", "llena una solicitud con sus ingresos mensuales, empleador y el monto que desea"),
    ("funcional", "El sistema debe consultar el score del cliente en el buró de crédito externo", "El sistema debe consultar el buró de crédito externo para obtener el score del cliente"),
    ("funcional", "El sistema debe calcular una oferta preliminar con monto, tasa y plazo", "el motor de reglas de crédito calcula una oferta preliminar: monto aprobado, tasa y plazo"),
    ("funcional", "El sistema debe permitir al cliente aceptar o rechazar la oferta", "El cliente puede aceptar o rechazar la oferta"),
    ("funcional", "El sistema debe permitir subir foto de identificación y comprobante de ingresos", "debe subir una foto de su identificación y un comprobante de ingresos"),
    ("funcional", "El sistema debe permitir a los analistas revisar, aprobar o rechazar solicitudes en un backoffice", "Los analistas de crédito (empleados de la financiera) revisan en un backoffice las solicitudes aceptadas"),
    ("funcional", "El sistema debe notificar al cliente por correo y SMS cada cambio de estado", "El cliente recibe una notificación por correo y SMS en cada cambio de estado"),
    ("funcional", "El sistema debe enviar la solicitud aprobada al core bancario para desembolso", "la solicitud se envía al core bancario para el desembolso"),
    ("no_funcional", "El sistema debe soportar 2000 personas usando el portal al mismo tiempo en campañas", "Se esperan unas 2000 personas usando el portal al mismo tiempo en campañas de marketing"),
    ("no_funcional", "El portal debe estar disponible 24x7", "El portal debe estar disponible 24x7"),
    ("no_funcional", "Las pantallas deben responder en menos de 2 segundos", "Las respuestas de las pantallas deben tardar menos de 2 segundos"),
    ("no_funcional", "El sistema debe cumplir la ley de protección de datos personales", "Se debe cumplir con la ley de protección de datos personales"),
    ("no_funcional", "El sistema debe registrar quién aprobó o rechazó cada solicitud", "Debe quedar registro de quién aprobó o rechazó cada solicitud"),
    # ALUCINACIÓN: no está en el documento
    ("no_funcional", "El sistema debe registrar los contratos firmados en blockchain", "los contratos se registran en blockchain"),
]


def _norm(t: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t)).strip()


def _extraccion(fragmento: str, primero: bool) -> dict:
    f = _norm(fragmento)
    reqs = [{"tipo": t, "descripcion": d, "cita": c} for t, d, c in _REQS if _norm(c) in f]
    if primero:
        reqs.append({"tipo": _REQS[-1][0], "descripcion": _REQS[-1][1], "cita": _REQS[-1][2]})
    return {
        "requerimientos": reqs,
        "actores": ["Cliente", "Analista de crédito"] if primero else [],
        "entidades": ["Cliente", "Solicitud de crédito", "Oferta", "Documento"] if primero else [],
        "integraciones_externas": ["Buró de crédito", "Core bancario", "Proveedor de correo y SMS",
                                   "SAP ERP"] if primero else [],  # SAP ERP = ALUCINACIÓN
    }

_DECISIONES = {
    "patron_arquitectura": {"opcion": "monolito_modular", "justificacion": "Un solo dominio (originación de crédito); RNF-01 se cubre con autoescalado."},
    "estilo_integracion": {"opcion": "hibrido", "justificacion": "RF-03 (buró tarda hasta 30 s) y RF-08 son asíncronos; las pantallas (RNF-03) son síncronas."},
    "base_datos": {"opcion": "relacional_postgresql", "justificacion": "Solicitudes, ofertas y decisiones son datos estructurados y transaccionales (RF-02, RF-15)."},  # RF-15 no existe
    "autenticacion": {"opcion": "mixto_ciam_y_corporativo", "justificacion": "Clientes externos se registran (RF-01) y analistas internos usan backoffice (RF-07)."},
}

_COMPONENTES = [
    {"nombre": "Portal Web Cliente", "tipo": "frontend", "responsabilidad": "Registro, solicitud, oferta y carga de documentos del cliente", "cubre": ["RF-01", "RF-02", "RF-05", "RF-06", "RNF-03"]},
    {"nombre": "Backoffice Analistas", "tipo": "frontend", "responsabilidad": "Revisión y aprobación de solicitudes por analistas", "cubre": ["RF-07"]},
    {"nombre": "API Originación", "tipo": "backend", "responsabilidad": "Lógica de solicitudes, motor de ofertas y auditoría", "cubre": ["RF-02", "RF-04", "RF-05", "RF-07", "RNF-01", "RNF-02", "RNF-05"]},
    {"nombre": "Adaptador Buró", "tipo": "integracion", "responsabilidad": "Consulta asíncrona de score al buró de crédito con reintentos", "cubre": ["RF-03"]},
    {"nombre": "Adaptador Core Bancario", "tipo": "integracion", "responsabilidad": "Envío de solicitudes aprobadas al core bancario", "cubre": ["RF-09"]},
    {"nombre": "Servicio Notificaciones", "tipo": "batch", "responsabilidad": "Envío de correo y SMS por eventos de estado", "cubre": ["RF-08"]},
    {"nombre": "Adaptador Correo SMS", "tipo": "integracion", "responsabilidad": "Conexión con el proveedor de correo y SMS", "cubre": ["RF-08"]},
    {"nombre": "Bus de Eventos", "tipo": "cola_mensajes", "responsabilidad": "Eventos de cambio de estado y consultas al buró", "cubre": ["RF-03", "RF-08"]},
    {"nombre": "BD Originación", "tipo": "base_datos", "responsabilidad": "Solicitudes, ofertas, decisiones y auditoría", "cubre": ["RF-02", "RNF-05"]},
]

_PREGUNTAS = [
    "¿Cuáles son las reglas exactas del motor de crédito (score mínimo, relación cuota/ingreso)?",
    "¿El buró ofrece API asíncrona o webhook, o hay que consultar periódicamente?",
    "¿Cuánto tiempo deben conservarse los documentos y datos de solicitudes rechazadas?",
    "¿El core bancario expone API, archivos batch o mensajería?",
    "¿Se requiere validación biométrica o de autenticidad de la identificación?",
    "¿Qué volumen diario de solicitudes se espera fuera de campañas?",
]

_RESUMEN = ("La solución digitaliza la originación de créditos personales, reduciendo la respuesta de 5 días "
            "a menos de 10 minutos. Se propone un monolito modular sobre PaaS de contenedores con PostgreSQL e "
            "integración híbrida: síncrona para las pantallas y asíncrona por eventos para el buró, las "
            "notificaciones y el core bancario. Al manejar datos personales y financieros expuestos a internet "
            "con criticidad alta, se aplican cifrado, WAF, auditoría, despliegue blue-green y operación "
            "multi-zona con disponibilidad de 99.95%.")  # 99.95% no está en el documento


class ChatSimulado:
    def __init__(self):
        self._vistas: set[str] = set()

    def chat(self, tarea: str, modelo: str, mensajes: list[dict], esquema: dict) -> str:
        primera = tarea not in self._vistas
        self._vistas.add(tarea)
        if tarea.startswith("extraer"):
            r = _extraccion(mensajes[-1]["content"], tarea == "extraer:0")
        elif tarea == "contexto":
            r = {"contiene_pii": True, "datos_financieros": True, "exposicion": "internet",
                 # 1.º: valor fuera del enum (validación); 2.º: subestima la criticidad (corrección)
                 "criticidad": "muy_alta" if primera else "media",
                 "usuarios_concurrentes": 2000,
                 "justificacion": "Maneja datos personales y financieros, expuesto a internet; una caída implica pérdida de ventas."}
        elif tarea.startswith("decision:"):
            r = _DECISIONES[tarea.split(":", 1)[1]]
        elif tarea.startswith("componentes"):
            comps = [dict(c, cubre=list(c["cubre"])) for c in _COMPONENTES]
            if tarea != "componentes:1":  # la 1.ª propuesta olvida RNF-04 -> lo detecta la trazabilidad
                comps[2]["cubre"].append("RNF-04")
                comps[8]["cubre"].append("RNF-04")
            r = {"componentes": comps}
        elif tarea == "preguntas":
            r = {"preguntas": _PREGUNTAS}
        elif tarea == "resumen":
            r = {"resumen": _RESUMEN}
        else:
            raise ValueError(f"Tarea no simulada: {tarea}")
        # Respeta los IDs válidos del esquema si el documento no es el de ejemplo
        texto = json.dumps(r, ensure_ascii=False)
        validos = re.findall(r'"(R(?:N)?F-\d\d)"', json.dumps(esquema))
        if tarea.startswith("componentes") and validos:
            for c in r["componentes"]:
                c["cubre"] = [x for x in c["cubre"] if x in validos]
            texto = json.dumps(r, ensure_ascii=False)
        return texto
