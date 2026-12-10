"""Verificación anti-alucinación: todo lo que dice el LLM se contrasta con el documento fuente.

Principios:
  1. Grounding: cada requerimiento trae una cita textual; si la cita no está en el fragmento,
     el requerimiento NO entra al diseño (queda "por confirmar").
  2. Seguridad conservadora: si el texto tiene señales de PII, dinero, internet o alta criticidad
     y el modelo dijo lo contrario, se corrige hacia lo más seguro y se deja alerta.
  3. Referencias válidas: los IDs citados en justificaciones deben existir.
  4. Cifras: los números del resumen deben aparecer en la fuente.
"""
import re
import unicodedata

from .modelos import Alerta, Contexto
from .texto import tokens

PESOS = {"alta": 15, "media": 7, "baja": 2}


def _normalizar(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t)).strip()


def cobertura(afirmacion: str, fuente: str) -> float:
    """Fracción de palabras significativas de la afirmación presentes en la fuente."""
    ta = set(tokens(afirmacion))
    return len(ta & set(tokens(fuente))) / len(ta) if ta else 0.0


def cita_respaldada(cita: str, fuente: str, umbral: float = 0.8) -> bool:
    """La cita debe estar literalmente en la fuente (o casi: tolera tildes y puntuación)."""
    c = _normalizar(cita)
    if len(c) < 8:
        return False
    return c in _normalizar(fuente) or cobertura(cita, fuente) >= umbral


def ids_citados(texto: str) -> list[str]:
    return re.findall(r"\bR(?:N)?F-\d+\b", texto)


def cifras_no_respaldadas(texto: str, fuente: str) -> list[str]:
    """Números del texto generado (>= 2 dígitos) que no existen en la fuente."""
    def numeros(t: str) -> list[str]:
        return re.findall(r"\d+(?:[.,]\d+)*", t)

    def plano(n: str) -> str:
        return n.replace(".", "").replace(",", "")

    texto = re.sub(r"\bR(?:N)?F-\d+\b", " ", texto)  # los IDs (RNF-03) no son cifras del negocio
    en_fuente = {plano(n) for n in numeros(fuente)}
    return [n for n in dict.fromkeys(numeros(texto)) if len(plano(n)) >= 2 and plano(n) not in en_fuente]


_NORMATIVA = re.compile(
    r"^\s*(la\s+|el\s+)?(ley|norma|normativa|reglamento|regulaci[oó]n|decreto|circular|cumplimiento|"
    r"pci[\s-]?dss|iso\s?\d+|gdpr|rgpd|lopd|sox)\b", re.IGNORECASE)


def es_normativa(texto: str) -> bool:
    """Leyes, normas y regulaciones: se cumplen con controles, no se integran como sistemas."""
    return bool(_NORMATIVA.match(texto))


def requerimiento_respaldado(descripcion: str, cita: str, fuente: str) -> bool:
    """Grounding de un requerimiento extraído.

    La cita debe estar (casi) literal en la fuente y, además, la descripción debe sostenerse:
    - o bien se parece al fragmento (>= 40 % de sus términos están ahí),
    - o bien es una paráfrasis de la cita anclada en cifras: todas sus cifras aparecen en la cita
      (ej. «soportar 2000 usuarios simultáneos» ← «2000 personas usando el portal al mismo tiempo»).
    """
    if not cita_respaldada(cita, fuente):
        return False
    if cobertura(descripcion, fuente) >= 0.4:
        return True
    cifras = re.findall(r"\d+(?:[.,]\d+)*", descripcion)
    comunes = {t for t in set(tokens(descripcion)) & set(tokens(cita)) if not t.isdigit()}
    return bool(cifras) and bool(comunes) and not cifras_no_respaldadas(descripcion, cita) \
        and cobertura(descripcion, cita) >= 0.2


# ---------- Señales para corregir la clasificación hacia lo más seguro ----------
_SENALES = {
    "pii": ["correo", "email", "documento de identidad", "dni", "cédula", "cedula", "teléfono", "telefono",
            "dirección", "direccion", "datos personales", "fecha de nacimiento", "identificación", "pasaporte"],
    "financiero": ["crédito", "credito", "tarjeta", "cuenta bancaria", "pago", "ingresos", "desembolso",
                   "tasa", "préstamo", "prestamo", "factura", "transferencia", "score"],
    "internet": ["web", "celular", "móvil", "movil", "app", "internet", "portal", "clientes", "público", "publico"],
    "critico": ["24x7", "24/7", "pérdida", "perdida", "crítico", "critico", "sin interrupción", "alta disponibilidad"],
}


def _senales(tipo: str, texto: str) -> list[str]:
    t = texto.lower()
    return [s for s in _SENALES[tipo] if re.search(rf"\b{re.escape(s)}\b", t)]


def corregir_contexto(ctx: Contexto, documento: str) -> tuple[Contexto, list[Alerta]]:
    alertas: list[Alerta] = []

    def corregir(campo: str, valor, senales: list[str]):
        alertas.append(Alerta("contexto", "media",
                              f"'{campo}' corregido de {getattr(ctx, campo)!r} a {valor!r} "
                              f"(señales en el documento: {', '.join(senales[:4])})"))
        setattr(ctx, campo, valor)

    if not ctx.contiene_pii and (s := _senales("pii", documento)):
        corregir("contiene_pii", True, s)
    if not ctx.datos_financieros and len(s := _senales("financiero", documento)) >= 2:
        corregir("datos_financieros", True, s)
    if ctx.exposicion == "interna" and len(s := _senales("internet", documento)) >= 2:
        corregir("exposicion", "internet", s)
    if ctx.criticidad != "alta" and (s := _senales("critico", documento)):
        corregir("criticidad", "alta", s)
    numeros = [int(n) for n in re.findall(r"(\d[\d.,]*)\s*(?:usuarios|personas|clientes)", documento.lower())
               for n in [n.replace(".", "").replace(",", "")] if n.isdigit()]
    if numeros and ctx.usuarios_concurrentes < max(numeros) * 0.5:
        corregir("usuarios_concurrentes", max(numeros), [f"{max(numeros)} usuarios"])
    return ctx, alertas


def indice_confianza(alertas: list[Alerta]) -> int:
    """0–100. Orientativo: resume cuánto tuvo que corregirse o descartarse."""
    return max(0, 100 - sum(PESOS.get(a.severidad, 0) for a in alertas))
