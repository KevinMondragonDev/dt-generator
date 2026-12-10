"""Presentación ejecutiva del DT en PowerPoint (16:9), lista para exponer el proyecto.

Todo el contenido sale del DT y de las reglas; los diagramas son las mismas imágenes del paquete.
"""
import io

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

from dtgen.dominio import infraestructura as I
from dtgen.dominio.diagramas import (diagrama_componentes, diagrama_contexto, diagrama_despliegue,
                                     diagrama_infraestructura)
from dtgen.dominio.modelos import DisenoTecnico
from dtgen.dominio.revision import datos_aprobacion, evaluar_puertas

from .diagramas import RenderDiagramas

AZUL, OSCURO, TENUE = RGBColor(0x2F, 0x5B, 0xD3), RGBColor(0x11, 0x1A, 0x2E), RGBColor(0x5D, 0x66, 0x79)
VERDE, ROJO, FONDO = RGBColor(0x1A, 0x7F, 0x45), RGBColor(0xC0, 0x39, 0x2B), RGBColor(0xF4, 0xF6, 0xFA)
ANCHO, ALTO = Inches(13.333), Inches(7.5)


def _recortar(texto: str, maximo: int) -> str:
    """Corta en la última frase o palabra completa antes del máximo."""
    if len(texto) <= maximo:
        return texto
    corte = texto[:maximo]
    punto = corte.rfind(". ")
    return corte[: punto + 1] if punto > maximo * 0.5 else corte.rsplit(" ", 1)[0] + "…"


class ExportadorPptx:
    extension = "pptx"
    tipo_mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    bajo_demanda = True  # se genera al descargar (incluye imágenes)

    def __init__(self, render: RenderDiagramas | None = None):
        self.render = render or RenderDiagramas()

    def exportar(self, dt: DisenoTecnico) -> bytes:
        self.dt = dt
        self.borrador = dt.estado != "aprobado"
        p = Presentation()
        p.slide_width, p.slide_height = ANCHO, ALTO
        self.p = p
        self._portada()
        self._texto("Resumen ejecutivo", [dt.resumen], tam=18)
        self._alcance()
        self._imagen("Contexto de la solución", diagrama_contexto(dt))
        self._requerimientos()
        self._decisiones()
        self._imagen("Arquitectura de componentes", diagrama_componentes(dt.alcance, dt.componentes))
        self._seguridad()
        self._despliegue()
        self._infraestructura()
        self._calidad()
        self._pendientes()
        self._cierre()
        buf = io.BytesIO()
        p.save(buf)
        return buf.getvalue()

    # ---------- diapositivas ----------
    def _portada(self):
        s = self._nueva(fondo=OSCURO)
        dt, ap = self.dt, datos_aprobacion(self.dt)
        self._caja(s, Inches(0.8), Inches(2.0), Inches(11.7), Inches(0.6), "DISEÑO TÉCNICO", 16, RGBColor(0x9F, 0xB4, 0xF0), True)
        self._caja(s, Inches(0.8), Inches(2.6), Inches(11.7), Inches(1.8), dt.nombre, 40, RGBColor(255, 255, 255), True)
        estado = (f"Aprobado por {ap['autor']} · {ap['fecha'][:10]}" if ap else "BORRADOR: pendiente de aprobación")
        self._caja(s, Inches(0.8), Inches(4.6), Inches(11.7), Inches(0.5),
                   f"Versión {dt.version} · {estado}", 16, VERDE if ap else RGBColor(0xFF, 0xB4, 0xA8))
        self._caja(s, Inches(0.8), Inches(6.6), Inches(11.7), Inches(0.4),
                   f"Generado con IA local y verificado por revisión humana · {dt.fecha}", 11, RGBColor(0x9A, 0xA4, 0xBC))

    def _alcance(self):
        dt, c = self.dt, self.dt.contexto
        s = self._titulo("Alcance y clasificación")
        self._lista(s, Inches(0.6), Inches(1.5), Inches(6), [
            ("Actores", ", ".join(dt.alcance.actores) or "—"),
            ("Entidades", ", ".join(dt.alcance.entidades) or "—"),
            ("Sistemas externos", ", ".join(dt.alcance.integraciones) or "—")])
        self._lista(s, Inches(7), Inches(1.5), Inches(5.7), [
            ("Datos personales", "Sí" if c.contiene_pii else "No"),
            ("Datos financieros", "Sí" if c.datos_financieros else "No"),
            ("Exposición", c.exposicion), ("Criticidad", c.criticidad),
            ("Usuarios concurrentes", f"{c.usuarios_concurrentes:,}".replace(",", "."))])

    def _requerimientos(self):
        dt = self.dt
        s = self._titulo(f"Requerimientos ({len(dt.requerimientos)})")
        filas = [[r.id, r.descripcion, ", ".join(dt.trazabilidad.get(r.id, [])) or "SIN CUBRIR"]
                 for r in dt.requerimientos]
        self._tabla(s, ["ID", "Requerimiento", "Lo implementa"], filas[:11], [Inches(1.0), Inches(7.6), Inches(3.6)], 11)
        if len(filas) > 11:
            self._caja(s, Inches(0.6), Inches(6.85), Inches(12), Inches(0.4),
                       f"… y {len(filas) - 11} más: ver el DT completo.", 11, TENUE)

    def _decisiones(self):
        s = self._titulo("Decisiones de arquitectura")
        filas = [[d.pregunta, d.opcion.replace("_", " "), _recortar(d.justificacion, 230),
                  "Arquitecto" if d.origen == "arquitecto" else ("IA · confirmada" if d.revisada else "IA · sin revisar")]
                 for d in self.dt.decisiones]
        self._tabla(s, ["Decisión", "Elección", "Por qué", "Origen"], filas,
                    [Inches(2.8), Inches(2.2), Inches(5.6), Inches(1.6)], 12)
        self._caja(s, Inches(0.6), Inches(6.85), Inches(12), Inches(0.4),
                   "Justificación completa de cada decisión (ADR) en el documento de diseño técnico.", 11, TENUE)

    def _seguridad(self):
        controles = self.dt.reglas.listas.get("seguridad", [])
        s = self._titulo(f"Seguridad ({len(controles)} controles obligatorios)")
        mitad = (len(controles) + 1) // 2
        for i, grupo in enumerate((controles[:mitad], controles[mitad:])):
            self._vinetas(s, Inches(0.6 + i * 6.2), Inches(1.4), Inches(6), [c.valor for c in grupo], 13)
        self._caja(s, Inches(0.6), Inches(6.85), Inches(12), Inches(0.4),
                   "Definidos por políticas corporativas (reglas deterministas), no por la IA.", 11, TENUE)

    def _despliegue(self):
        dt = self.dt
        s = self._titulo("Plataforma, despliegue y continuidad")
        png = self.render.png(diagrama_despliegue(dt))
        self._insertar_png(s, png, Inches(0.6), Inches(1.3), Inches(12.1), Inches(2.4))
        v = dt.reglas.valor
        self._lista(s, Inches(0.6), Inches(4.0), Inches(6), [
            ("Plataforma", str(v("plataforma_base", "Por definir"))),
            ("Estrategia", str(v("estrategia_deploy", "—")).replace("_", " ")),
            ("RTO / RPO", f"{v('rto', '—')} / {v('rpo', '—')}")])
        self._vinetas(s, Inches(7), Inches(4.0), Inches(5.7),
                      [i.valor for i in dt.reglas.listas.get("observabilidad", [])][:6], 12)

    def _infraestructura(self):
        dt = self.dt
        plan = dt.infraestructura
        infra = diagrama_infraestructura(dt)
        if not infra:
            return
        s = self._titulo(f"Infraestructura y red · {plan['proveedor_nombre']}")
        alto = self._insertar_png(s, self.render.png(infra), Inches(0.6), Inches(1.25), Inches(12.1), Inches(3.2))
        pares = I.resumen(plan)[1:]  # el proveedor ya está en el título
        mitad = (len(pares) + 1) // 2
        y = Inches(1.25) + alto + Inches(0.35)
        self._lista(s, Inches(0.6), y, Inches(5.9), pares[:mitad], tam=13)
        self._lista(s, Inches(6.8), y, Inches(5.9), pares[mitad:], tam=13)

        t = I.tablas(plan)
        s = self._titulo(f"{plan['landing_zone']['unidad']} y workspaces por ambiente")
        enc, filas = t["landing_zone"]
        self._tabla(s, enc, filas, [Inches(x) for x in (1.1, 3.0, 2.6, 2.4, 1.7, 0.9)], 12)
        prod = next(a for a in plan["ambientes"] if a["produccion"])
        niveles: dict[str, list] = {}
        for x in prod["subredes"]:
            niveles.setdefault(x["nivel"], []).append(x)
        subred = [[I.NIVELES.get(n, n), " · ".join(x["cidr"] for x in xs), xs[0]["uso"]] for n, xs in niveles.items()]
        y = Inches(1.4) + Inches(0.4) * (len(filas) + 1) + Inches(0.6)
        self._caja(s, Inches(0.6), y - Inches(0.45), Inches(12), Inches(0.3),
                   f"Subredes de producción · {prod['cidr']} · {len(prod['zonas'])} zona(s): {', '.join(prod['zonas'])}",
                   13, TENUE, True)
        self._tabla(s, ["Nivel", "CIDR por zona", "Uso"], subred,
                    [Inches(x) for x in (1.8, 5.6, 4.3)], 11, y=y)

    def _calidad(self):
        dt = self.dt
        s = self._titulo("Calidad y verificación")
        puertas = evaluar_puertas(dt)
        self._tabla(s, ["Puerta de calidad", "Estado", "Detalle"],
                    [[p.nombre, "✔ Cumple" if p.ok else "✘ Pendiente", p.detalle] for p in puertas],
                    [Inches(4.6), Inches(1.7), Inches(5.9)], 12)
        resueltas = sum(1 for a in dt.alertas if a.resuelta)
        self._caja(s, Inches(0.6), Inches(6.5), Inches(12), Inches(0.6),
                   f"Trazabilidad: {len(dt.requerimientos) - len(dt.sin_cubrir)}/{len(dt.requerimientos)} requerimientos · "
                   f"Alertas resueltas: {resueltas}/{len(dt.alertas)} · Índice de confianza de la IA: {dt.confianza}/100", 13, OSCURO)

    def _pendientes(self):
        dt = self.dt
        diferidas = [p for p in dt.preguntas if p.estado == "diferida"]
        abiertas = [p for p in dt.preguntas if p.estado == "abierta"]
        respondidas = [p for p in dt.preguntas if p.estado == "respondida"]
        s = self._titulo("Pendientes y decisiones de negocio")
        items = [f"Diferida: {p.texto}" for p in diferidas] + [f"Abierta: {p.texto}" for p in abiertas]
        if not items:
            items = ["No hay preguntas abiertas ni diferidas."]
        self._vinetas(s, Inches(0.6), Inches(1.4), Inches(12.1), items[:8], 14)
        self._caja(s, Inches(0.6), Inches(6.85), Inches(12), Inches(0.4),
                   f"{len(respondidas)} respondidas · {len(diferidas)} diferidas · {len(abiertas)} abiertas", 11, TENUE)

    def _cierre(self):
        s = self._nueva(fondo=OSCURO)
        ap = datos_aprobacion(self.dt)
        self._caja(s, Inches(0.8), Inches(2.4), Inches(11.7), Inches(1), "Próximos pasos", 36, RGBColor(255, 255, 255), True)
        pasos = (["Iniciar construcción según el DT aprobado", "Atender las preguntas diferidas con negocio",
                  "Configurar el pipeline y los ambientes definidos"] if ap else
                 ["Completar las puertas de calidad pendientes", "Aprobar el DT", "Iniciar construcción"])
        caja = s.shapes.add_textbox(Inches(0.8), Inches(3.6), Inches(11.7), Inches(2.5)).text_frame
        for i, t in enumerate(pasos):
            par = caja.paragraphs[0] if i == 0 else caja.add_paragraph()
            par.text = f"{i + 1}.  {t}"
            par.font.size, par.font.color.rgb = Pt(20), RGBColor(0xDD, 0xE3, 0xF2)

    # ---------- utilidades ----------
    def _nueva(self, fondo: RGBColor | None = None):
        s = self.p.slides.add_slide(self.p.slide_layouts[6])
        if fondo is not None:
            s.background.fill.solid()
            s.background.fill.fore_color.rgb = fondo
        if self.borrador:
            self._caja(s, Inches(10.6), Inches(0.15), Inches(2.5), Inches(0.4), "BORRADOR", 12, ROJO, True, PP_ALIGN.RIGHT)
        return s

    def _titulo(self, texto: str):
        s = self._nueva()
        barra = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.18), ALTO)
        barra.fill.solid()
        barra.fill.fore_color.rgb = AZUL
        barra.line.fill.background()
        self._caja(s, Inches(0.6), Inches(0.45), Inches(10), Inches(0.8), texto, 28, OSCURO, True)
        self._caja(s, Inches(0.6), Inches(7.05), Inches(10), Inches(0.3), self.dt.nombre, 9, TENUE)
        return s

    def _texto(self, titulo: str, parrafos: list[str], tam: int = 16):
        s = self._titulo(titulo)
        tf = s.shapes.add_textbox(Inches(0.6), Inches(1.5), Inches(12.1), Inches(5.2)).text_frame
        tf.word_wrap = True
        for i, t in enumerate(parrafos):
            par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            par.text, par.font.size, par.font.color.rgb = t, Pt(tam), OSCURO
            par.line_spacing = 1.25

    def _imagen(self, titulo: str, diagrama):
        s = self._titulo(titulo)
        self._insertar_png(s, self.render.png(diagrama), Inches(0.6), Inches(1.3), Inches(12.1), Inches(5.6))

    @staticmethod
    def _insertar_png(s, png: bytes, x, y, ancho_max, alto_max):
        from PIL import Image
        w, h = Image.open(io.BytesIO(png)).size
        escala = min(ancho_max / w, alto_max / h)
        ancho, alto = Emu(int(w * escala)), Emu(int(h * escala))
        s.shapes.add_picture(io.BytesIO(png), x + (ancho_max - ancho) // 2, y, ancho, alto)
        return alto

    @staticmethod
    def _caja(s, x, y, w, h, texto, tam, color, negrita=False, alinear=PP_ALIGN.LEFT):
        tf = s.shapes.add_textbox(x, y, w, h).text_frame
        tf.word_wrap = True
        par = tf.paragraphs[0]
        par.text, par.alignment = texto, alinear
        par.font.size, par.font.bold, par.font.color.rgb = Pt(tam), negrita, color

    @staticmethod
    def _lista(s, x, y, w, pares, tam: int = 17):
        tf = s.shapes.add_textbox(x, y, w, Inches(5)).text_frame
        tf.word_wrap = True
        for i, (k, v) in enumerate(pares):
            par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            r1 = par.add_run()
            r1.text, r1.font.size, r1.font.bold, r1.font.color.rgb = f"{k}\n", Pt(12), True, TENUE
            r2 = par.add_run()
            r2.text, r2.font.size, r2.font.color.rgb = v, Pt(tam), OSCURO
            par.space_after = Pt(12 if tam > 14 else 6)

    @staticmethod
    def _vinetas(s, x, y, w, items, tam):
        tf = s.shapes.add_textbox(x, y, w, Inches(5.3)).text_frame
        tf.word_wrap = True
        for i, t in enumerate(items):
            par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            par.text, par.font.size, par.font.color.rgb = f"•  {t}", Pt(tam), OSCURO
            par.space_after = Pt(6)

    @staticmethod
    def _tabla(s, encabezados, filas, anchos, tam, y=Inches(1.4), alto_fila=Inches(0.4)):
        alto = alto_fila * (len(filas) + 1)
        t = s.shapes.add_table(len(filas) + 1, len(encabezados), Inches(0.6), y, sum(anchos, Emu(0)), alto).table
        for j, w in enumerate(anchos):
            t.columns[j].width = w
        for j, e in enumerate(encabezados):
            celda = t.cell(0, j)
            celda.text = e
            celda.fill.solid()
            celda.fill.fore_color.rgb = OSCURO
            f = celda.text_frame.paragraphs[0].font
            f.size, f.bold, f.color.rgb = Pt(tam), True, RGBColor(255, 255, 255)
        for i, fila in enumerate(filas, 1):
            for j, v in enumerate(fila):
                celda = t.cell(i, j)
                celda.text = str(v)
                celda.fill.solid()
                celda.fill.fore_color.rgb = FONDO if i % 2 else RGBColor(255, 255, 255)
                f = celda.text_frame.paragraphs[0].font
                f.size, f.color.rgb = Pt(tam), (ROJO if v in ("SIN CUBRIR", "✘ Pendiente") else OSCURO)
