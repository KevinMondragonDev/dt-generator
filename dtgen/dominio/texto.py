"""Utilidades de texto del dominio: tokenización, similitud y fragmentación."""
import re

_STOP = set("""de la el los las un una unos unas y o en con por para del al se que su sus es son
debe deben como mas más sin sobre entre cada cuando este esta estos estas ese esa lo le les no si ya
hay ser está tiene puede pueden desde hasta todo toda todos todas otro otra sistema""".split())


def tokens(texto: str) -> list[str]:
    """Palabras significativas; el prefijo de 6 letras actúa como 'stemming' barato en español."""
    palabras = re.findall(r"[a-záéíóúñü0-9]+", texto.lower())
    return [w[:6] for w in palabras if w not in _STOP and len(w) > 2]


def similares(a: str, b: str, umbral: float = 0.6) -> bool:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return a.strip().lower() == b.strip().lower()
    return len(ta & tb) / len(ta | tb) >= umbral


def unicos(items: list[str]) -> list[str]:
    resultado: list[str] = []
    for it in (x.strip() for x in items):
        if it and not any(it.lower() == r.lower() or similares(it, r, 0.75) for r in resultado):
            resultado.append(it)
    return resultado


def fragmentar(texto: str, max_chars: int = 1500) -> list[str]:
    """Agrupa párrafos hasta max_chars arrastrando el último título como contexto."""
    fragmentos, actual, titulo = [], "", ""
    for parrafo in re.split(r"\n\s*\n", texto):
        p = parrafo.strip()
        if not p:
            continue
        if p.startswith("#"):
            titulo = p.splitlines()[0].lstrip("# ").strip()
        if actual and len(actual) + len(p) > max_chars:
            fragmentos.append(actual.strip())
            actual = f"[{titulo}]\n" if titulo else ""
        actual += p + "\n\n"
    if actual.strip():
        fragmentos.append(actual.strip())
    return fragmentos
