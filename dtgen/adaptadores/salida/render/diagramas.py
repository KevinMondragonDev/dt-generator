"""Dibuja los diagramas del dominio en SVG (vectorial, para web y documentos) y PNG (Word, PowerPoint)."""
import io
from functools import lru_cache
from html import escape

from PIL import Image, ImageDraw, ImageFont

from dtgen.dominio.diagramas import Diagrama, Lienzo, distribuir, partir

# relleno, borde por forma
ESTILO = {
    "actor": ("#eef2ff", "#7b8fd6"), "servicio": ("#e9f7ef", "#5fae84"), "datos": ("#fff4e0", "#d39a3a"),
    "cola": ("#fff4e0", "#d39a3a"), "integracion": ("#f3ecff", "#9b7ad1"), "externo": ("#f1f3f7", "#8a93a8"),
    "sistema": ("#2f5bd3", "#2449ad"), "ambiente": ("#e8f3ff", "#5b8fd6"), "herramienta": ("#f4f6fa", "#8a93a8"),
}
TEXTO, LINEA, TENUE = "#1b2232", "#8a93a8", "#5d6679"


def _curva(c1, c2):
    if abs(c1.x - c2.x) < 1:  # misma columna: conector vertical (borde inferior -> superior, o al revés)
        x = c1.x + c1.w / 2
        y1, y2 = (c1.y + c1.h, c2.y) if c1.y < c2.y else (c1.y, c2.y + c2.h)
        dy = (y2 - y1) / 3
        return (x, y1), (x, y1 + dy), (x, y2 - dy), (x, y2)
    x1, y1, x2, y2 = c1.x + c1.w, c1.y + c1.h / 2, c2.x, c2.y + c2.h / 2
    dx = max(30.0, (x2 - x1) / 2)
    return (x1, y1), (x1 + dx, y1), (x2 - dx, y2), (x2, y2)


class RenderDiagramas:
    """Implementa el puerto RenderDiagramas."""

    # ---------------- SVG ----------------
    def svg(self, d: Diagrama) -> str:
        L = distribuir(d)
        p = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {L.ancho:.0f} {L.alto + 30:.0f}" '
             f'width="{L.ancho:.0f}" height="{L.alto + 30:.0f}" font-family="Segoe UI, Arial, sans-serif">',
             f'<title>{escape(d.titulo)}</title>',
             '<defs><marker id="f" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINEA}"/></marker></defs>',
             f'<rect width="100%" height="100%" fill="#ffffff"/>',
             f'<text x="20" y="22" font-size="15" font-weight="700" fill="{TEXTO}">{escape(d.titulo)}</text>']
        desplaz = 30
        for texto, x in L.encabezados:
            p.append(f'<text x="{x:.0f}" y="{desplaz + 40}" font-size="11" font-weight="700" fill="{TENUE}" '
                     f'letter-spacing="0.5">{escape(texto.upper())}</text>')
        for a in d.aristas:
            c1, c2 = L.cajas.get(a.origen), L.cajas.get(a.destino)
            if not c1 or not c2:
                continue
            (x1, y1), (cx1, cy1), (cx2, cy2), (x2, y2) = _curva(c1, c2)
            guion = ' stroke-dasharray="5 4"' if a.punteada else ""
            p.append(f'<path d="M{x1:.1f},{y1 + desplaz:.1f} C{cx1:.1f},{cy1 + desplaz:.1f} {cx2:.1f},{cy2 + desplaz:.1f} '
                     f'{x2:.1f},{y2 + desplaz:.1f}" fill="none" stroke="{LINEA}" stroke-width="1.4"{guion} marker-end="url(#f)"/>')
            if a.etiqueta:
                mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + desplaz
                p.append(f'<text x="{mx:.0f}" y="{my - 5:.0f}" font-size="10.5" fill="{TENUE}" text-anchor="middle" '
                         f'paint-order="stroke" stroke="#fff" stroke-width="3">{escape(a.etiqueta)}</text>')
        for n in d.nodos:
            c = L.cajas[n.id]
            relleno, borde = ESTILO.get(n.forma, ESTILO["servicio"])
            radio = c.h / 2 if n.forma in ("actor", "ambiente") else 8
            p.append(f'<g><title>{escape(n.etiqueta + (": " + n.detalle if n.detalle else ""))}</title>'
                     f'<rect x="{c.x:.0f}" y="{c.y + desplaz:.0f}" width="{c.w:.0f}" height="{c.h:.0f}" rx="{radio:.0f}" '
                     f'fill="{relleno}" stroke="{borde}" stroke-width="1.3"/>')
            if n.forma == "datos":  # cilindro: elipse superior
                p.append(f'<ellipse cx="{c.x + c.w / 2:.0f}" cy="{c.y + desplaz + 7:.0f}" rx="{c.w / 2 - 6:.0f}" ry="4" '
                         f'fill="none" stroke="{borde}" stroke-width="1"/>')
            color = "#ffffff" if n.forma == "sistema" else TEXTO
            lineas = partir(("👤 " if n.forma == "actor" else "") + n.etiqueta, max_chars=int(c.w / 7))
            total = len(lineas) + (1 if n.sub else 0)
            y0 = c.y + desplaz + c.h / 2 - (total - 1) * 7 + 4
            for i, linea in enumerate(lineas):
                p.append(f'<text x="{c.x + c.w / 2:.0f}" y="{y0 + i * 14:.0f}" font-size="12" text-anchor="middle" '
                         f'fill="{color}"{" font-weight=\"600\"" if n.forma == "sistema" else ""}>{escape(linea)}</text>')
            if n.sub:
                p.append(f'<text x="{c.x + c.w / 2:.0f}" y="{y0 + len(lineas) * 14:.0f}" font-size="10.5" '
                         f'text-anchor="middle" fill="{TENUE}" font-family="Consolas, monospace">{escape(n.sub)}</text>')
            p.append("</g>")
        p.append("</svg>")
        return "\n".join(p)

    # ---------------- PNG ----------------
    def png(self, d: Diagrama, escala: float = 2.0) -> bytes:
        L: Lienzo = distribuir(d)
        desplaz = 30
        img = Image.new("RGB", (int(L.ancho * escala), int((L.alto + desplaz) * escala)), "white")
        g = ImageDraw.Draw(img)
        s = lambda v: v * escala  # noqa: E731
        g.text((s(20), s(10)), d.titulo, fill=TEXTO, font=_fuente(int(s(15)), True))
        for texto, x in L.encabezados:
            g.text((s(x), s(desplaz + 30)), texto.upper(), fill=TENUE, font=_fuente(int(s(10.5)), True))
        trazos = []
        for a in d.aristas:
            c1, c2 = L.cajas.get(a.origen), L.cajas.get(a.destino)
            if c1 and c2:
                trazos.append((a, _simplificar([(s(x), s(y + desplaz)) for x, y in _bezier(*_curva(c1, c2))])))
        etiquetas = []
        for a, pts in trazos:  # 1) fondos de etiqueta (antes que las líneas: nunca las tapan)
            if a.etiqueta:
                f = _fuente(int(s(10)))
                mx, my = (pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2
                pos = (mx - g.textlength(a.etiqueta, font=f) / 2, my - s(21))
                x0, y0, x1, y1 = g.textbbox(pos, a.etiqueta, font=f)
                g.rectangle([x0 - s(3), y0 - s(1), x1 + s(3), y1 + s(1)], fill="white")
                etiquetas.append((pos, a.etiqueta, f))
        ancho_linea = max(1, int(s(1.3)))
        for a, pts in trazos:  # 2) líneas y flechas
            if a.punteada:
                _punteada(g, pts, s(5), s(4), ancho_linea)
            else:
                g.line(pts, fill=LINEA, width=ancho_linea, joint="curve")
            (xa, ya), (xb, yb) = pts[-2], pts[-1]
            _flecha(g, xa, ya, xb, yb, s(7))
        for pos, texto, f in etiquetas:  # 3) texto de etiquetas
            g.text(pos, texto, fill=TENUE, font=f)
        for n in d.nodos:
            c = L.cajas[n.id]
            relleno, borde = ESTILO.get(n.forma, ESTILO["servicio"])
            caja = [s(c.x), s(c.y + desplaz), s(c.x + c.w), s(c.y + c.h + desplaz)]
            radio = s(c.h / 2) if n.forma in ("actor", "ambiente") else s(8)
            g.rounded_rectangle(caja, radius=radio, fill=relleno, outline=borde, width=max(1, int(s(1.3))))
            if n.forma == "datos":
                g.ellipse([s(c.x + 6), s(c.y + desplaz + 3), s(c.x + c.w - 6), s(c.y + desplaz + 11)], outline=borde)
            color = "#ffffff" if n.forma == "sistema" else TEXTO
            f = _fuente(int(s(12)), n.forma == "sistema")
            lineas = partir(n.etiqueta, max_chars=int(c.w / 7))
            alto_linea = s(14)
            total = len(lineas) + (1 if n.sub else 0)
            y0 = s(c.y + desplaz + c.h / 2) - alto_linea * total / 2
            for i, linea in enumerate(lineas):
                ancho = g.textlength(linea, font=f)
                g.text((s(c.x + c.w / 2) - ancho / 2, y0 + i * alto_linea), linea, fill=color, font=f)
            if n.sub:
                fs = _fuente(int(s(10)))
                ancho = g.textlength(n.sub, font=fs)
                g.text((s(c.x + c.w / 2) - ancho / 2, y0 + len(lineas) * alto_linea + s(1)), n.sub, fill=TENUE, font=fs)
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue()


def _bezier(p0, p1, p2, p3, n: int = 24):
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        yield (u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0],
               u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1])


def _simplificar(pts):
    """Redondea y quita puntos colineales: PIL deja huecos al unir muchos segmentos casi rectos."""
    pts = [(round(x), round(y)) for x, y in pts]
    if pts[0][1] == pts[-1][1]:
        return [pts[0], (pts[-1][0] - 4, pts[-1][1]), pts[-1]]
    if pts[0][0] == pts[-1][0]:  # vertical
        signo = 1 if pts[-1][1] > pts[0][1] else -1
        return [pts[0], (pts[-1][0], pts[-1][1] - 4 * signo), pts[-1]]  # recta: un tramo (+ punto para orientar la flecha)
    salida = [pts[0]]
    for p in pts[1:]:
        if p != salida[-1]:
            salida.append(p)
    return salida


def _punteada(g, pts, trazo, hueco, ancho):
    """Línea discontinua por distancia recorrida (independiente de cuántos puntos tenga la curva)."""
    import math
    dibujar, resto, actual = True, trazo, [pts[0]]
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        largo = math.hypot(x2 - x1, y2 - y1)
        hecho = 0.0
        while largo - hecho > resto:
            hecho += resto
            t = hecho / largo
            p = (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
            if dibujar:
                g.line(actual + [p], fill=LINEA, width=ancho)
            dibujar, resto, actual = not dibujar, (hueco if dibujar else trazo), [p]
        resto -= largo - hecho
        actual.append((x2, y2))
    if dibujar and len(actual) > 1:
        g.line(actual, fill=LINEA, width=ancho)


def _flecha(g, xa, ya, xb, yb, tam):
    import math
    ang = math.atan2(yb - ya, xb - xa)
    izq = (xb - tam * math.cos(ang - 0.45), yb - tam * math.sin(ang - 0.45))
    der = (xb - tam * math.cos(ang + 0.45), yb - tam * math.sin(ang + 0.45))
    g.polygon([(xb, yb), izq, der], fill=LINEA)


@lru_cache(maxsize=16)
def _fuente(tam: int, negrita: bool = False):
    nombres = (["DejaVuSans-Bold.ttf", "arialbd.ttf", "segoeuib.ttf"] if negrita else
               ["DejaVuSans.ttf", "arial.ttf", "segoeui.ttf"])
    for nombre in nombres:
        try:
            return ImageFont.truetype(nombre, tam)
        except OSError:
            continue
    return ImageFont.load_default(tam)
