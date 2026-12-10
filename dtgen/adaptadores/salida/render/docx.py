"""Exportador del DT a Word (.docx) con python-docx: el formato que suele pedir negocio."""
import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from dtgen.dominio.modelos import DisenoTecnico
from dtgen.dominio import infraestructura as I
from dtgen.dominio.diagramas import (diagrama_componentes, diagrama_contexto, diagrama_despliegue,
                                     diagrama_infraestructura)
from dtgen.dominio.revision import datos_aprobacion, evaluar_puertas

from .diagramas import RenderDiagramas

_ESTADOS = {"en_revision": "EN REVISIÓN (borrador)", "aprobado": "APROBADO"}


# anchos (pulgadas, total ~6.5) por tabla, identificada por sus encabezados
_ANCHOS = {
    ("Campo", "Valor"): [2.0, 4.5], ("Atributo", "Valor"): [2.5, 4.0],
    ("ID", "Tipo", "Descripción"): [0.8, 1.1, 4.6],
    ("Componente", "Tipo", "Responsabilidad", "Cubre"): [1.7, 1.0, 2.6, 1.2],
    ("Requerimiento", "Componentes"): [1.3, 5.2], ("Control", "Origen (regla)"): [4.4, 2.1],
    ("Pregunta", "Estado", "Respuesta"): [3.4, 0.9, 2.2], ("Puerta", "Resultado", "Detalle"): [2.4, 0.8, 3.3],
    ("Severidad", "Tipo", "Detalle", "Resolución"): [0.8, 1.0, 2.6, 2.1],
    ("Versión", "Fecha", "Autor", "Acción"): [0.7, 1.5, 1.4, 2.9],
    ("Ambiente", "Nivel", "CIDR por zona"): [0.9, 1.5, 4.1],
    ("Capacidad", "Servicio", "Motivo"): [1.6, 2.4, 2.5],
    ("Ambiente", "Cómputo", "Base de datos", "Respaldo"): [0.8, 2.2, 2.0, 1.5],
    ("Origen", "Destino", "Puerto", "Motivo"): [1.5, 2.0, 1.0, 2.0],
    ("Sistema", "Vía", "Seguridad"): [1.5, 2.5, 2.5],
}


class ExportadorDocx:
    extension = "docx"
    tipo_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    bajo_demanda = True  # se genera al descargar (incluye imágenes)

    def __init__(self, render: RenderDiagramas | None = None):
        self.render = render or RenderDiagramas()

    def _diagrama(self, doc, diagrama):
        doc.add_picture(io.BytesIO(self.render.png(diagrama)), width=Inches(6.5))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        pie = doc.add_paragraph(diagrama.titulo)
        pie.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pie.runs[0].italic, pie.runs[0].font.size = True, Pt(9)

    def exportar(self, dt: DisenoTecnico) -> bytes:
        doc = Document()
        estilo = doc.styles["Normal"]
        estilo.font.name, estilo.font.size = "Calibri", Pt(10.5)

        ap = datos_aprobacion(dt)
        doc.add_heading(f"Diseño Técnico: {dt.nombre}", 0)
        self._tabla(doc, ["Campo", "Valor"], [
            ["Estado", _ESTADOS.get(dt.estado, dt.estado)],
            ["Versión", str(dt.version)],
            ["Fecha de generación", dt.fecha],
            ["Índice de confianza (IA)", f"{dt.confianza}/100"],
            ["Requerimientos", str(len(dt.requerimientos))],
            ["Aprobado por", f"{ap['autor']} · {ap['fecha'][:16].replace('T', ' ')}" if ap else "—"],
        ])
        if dt.estado != "aprobado":
            p = doc.add_paragraph()
            r = p.add_run("BORRADOR: este documento no ha pasado todas las puertas de calidad.")
            r.bold, r.font.color.rgb = True, RGBColor(0xC0, 0x39, 0x2B)

        doc.add_heading("1. Resumen ejecutivo", 1)
        doc.add_paragraph(dt.resumen)

        doc.add_heading("2. Alcance", 1)
        for etiqueta, items in (("Actores", dt.alcance.actores), ("Entidades", dt.alcance.entidades),
                                ("Integraciones externas", dt.alcance.integraciones)):
            self._viñeta(doc, f"{etiqueta}: ", ", ".join(items) or "—")
        self._diagrama(doc, diagrama_contexto(dt))

        doc.add_heading("3. Requerimientos", 1)
        self._tabla(doc, ["ID", "Tipo", "Descripción"],
                    [[r.id, "Funcional" if r.tipo == "funcional" else "No funcional", r.descripcion]
                     for r in dt.requerimientos])

        doc.add_heading("4. Clasificación", 1)
        c = dt.contexto
        self._tabla(doc, ["Atributo", "Valor"], [
            ["Datos personales", "Sí" if c.contiene_pii else "No"],
            ["Datos financieros", "Sí" if c.datos_financieros else "No"],
            ["Exposición", c.exposicion], ["Criticidad", c.criticidad],
            ["Usuarios concurrentes", str(c.usuarios_concurrentes)]])

        doc.add_heading("5. Decisiones de arquitectura (ADR)", 1)
        for i, d in enumerate(dt.decisiones, 1):
            doc.add_heading(f"ADR-{i}: {d.pregunta}", 2)
            self._viñeta(doc, "Decisión: ", d.opcion)
            self._viñeta(doc, "Justificación: ", d.justificacion)
            self._viñeta(doc, "Origen: ", "Arquitecto" if d.origen == "arquitecto" else
                         ("IA, confirmada" if d.revisada else "IA, sin revisar"))

        doc.add_heading("6. Componentes", 1)
        self._tabla(doc, ["Componente", "Tipo", "Responsabilidad", "Cubre"],
                    [[x.nombre, x.tipo, x.responsabilidad, ", ".join(x.cubre)] for x in dt.componentes])
        self._diagrama(doc, diagrama_componentes(dt.alcance, dt.componentes))

        doc.add_heading("7. Matriz de trazabilidad", 1)
        self._tabla(doc, ["Requerimiento", "Componentes"],
                    [[k, ", ".join(v) or "SIN CUBRIR"] for k, v in dt.trazabilidad.items()])

        doc.add_heading("8. Seguridad", 1)
        self._tabla(doc, ["Control", "Origen (regla)"],
                    [[i.valor, i.regla] for i in dt.reglas.listas.get("seguridad", [])])

        doc.add_heading("9. Plataforma", 1)
        self._viñeta(doc, "Plataforma base: ", str(dt.reglas.valor("plataforma_base", "Por definir")))
        for i in dt.reglas.listas.get("plataforma", []):
            doc.add_paragraph(i.valor, style="List Bullet")

        doc.add_heading("10. Deploy y ambientes", 1)
        self._viñeta(doc, "Estrategia: ", str(dt.reglas.valor("estrategia_deploy", "Por definir")))
        self._viñeta(doc, "Ambientes: ", " → ".join(dt.reglas.valor("ambientes", [])))
        self._diagrama(doc, diagrama_despliegue(dt))
        for i in dt.reglas.listas.get("deploy", []):
            doc.add_paragraph(i.valor, style="List Bullet")
        self._infraestructura(doc, dt)

        doc.add_heading("11. Observabilidad y continuidad", 1)
        self._viñeta(doc, "RTO / RPO: ", f"{dt.reglas.valor('rto', '—')} / {dt.reglas.valor('rpo', '—')}")
        for i in dt.reglas.listas.get("observabilidad", []):
            doc.add_paragraph(i.valor, style="List Bullet")

        doc.add_heading("12. Preguntas para negocio", 1)
        self._tabla(doc, ["Pregunta", "Estado", "Respuesta"],
                    [[p.texto, p.estado, p.respuesta or "—"] for p in dt.preguntas])

        doc.add_heading("13. Verificación y puertas de calidad", 1)
        self._tabla(doc, ["Puerta", "Resultado", "Detalle"],
                    [[p.nombre, "✔" if p.ok else "✘", p.detalle] for p in evaluar_puertas(dt)])
        if dt.alertas:
            doc.add_heading("Alertas de verificación", 2)
            self._tabla(doc, ["Severidad", "Tipo", "Detalle", "Resolución"],
                        [[a.severidad, a.tipo, a.mensaje, a.nota if a.resuelta else "Pendiente"] for a in dt.alertas])

        if dt.historial:
            doc.add_heading("Historial de cambios", 1)
            self._tabla(doc, ["Versión", "Fecha", "Autor", "Acción"],
                        [[str(h.get("version")), h.get("fecha", ""), h.get("autor", ""), h.get("accion", "")]
                         for h in dt.historial])

        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    def _infraestructura(self, doc, dt: DisenoTecnico):
        if not dt.infraestructura.get("ambientes"):
            return
        doc.add_heading("10.1 Infraestructura, red y workspaces", 2)
        doc.add_paragraph("Uso de cada nivel de subred: " + "; ".join(f"{I.NIVELES[k]}: {v.lower()}" for k, v in I.USOS.items()) + ".")
        for k, v in I.resumen(dt.infraestructura):
            self._viñeta(doc, f"{k}: ", v)
        infra = diagrama_infraestructura(dt)
        if infra:
            self._diagrama(doc, infra)
        t = I.tablas(dt.infraestructura)
        for clave, titulo in (("landing_zone", "Cuentas, suscripciones o proyectos y workspaces por ambiente"),
                              ("subredes_por_nivel", "Subredes por ambiente y nivel (una por zona)"),
                              ("servicios", "Servicios administrados"),
                              ("dimensionamiento", "Dimensionamiento inicial (validar con pruebas de carga)"),
                              ("flujos", "Reglas de red (todo lo no listado se deniega)"),
                              ("conectividad", "Conectividad con sistemas externos")):
            encabezados, filas = t[clave]
            if filas:
                doc.add_heading(titulo, 3)
                anchos = [0.75, 2.05, 1.55, 1.4, 1.05, 0.55] if clave == "landing_zone" else None
                self._tabla(doc, encabezados, filas, anchos)

    @staticmethod
    def _viñeta(doc, etiqueta: str, texto: str):
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(etiqueta).bold = True
        p.add_run(texto)

    @staticmethod
    def _tabla(doc, encabezados: list[str], filas: list[list[str]], anchos: list[float] | None = None):
        t = doc.add_table(rows=1, cols=len(encabezados))
        t.style = "Light Grid Accent 1"
        anchos = anchos or _ANCHOS.get(tuple(encabezados))
        for celda, texto in zip(t.rows[0].cells, encabezados):
            celda.text = texto
            celda.paragraphs[0].runs[0].bold = True
        for fila in filas:
            for celda, texto in zip(t.add_row().cells, fila):
                celda.text = str(texto)
        if anchos:  # columnas proporcionales al contenido (Word reparte en partes iguales por defecto)
            t.autofit = False
            for col, w in zip(t.columns, anchos):  # rejilla de la tabla (LibreOffice y Google Docs la usan)
                col.width = Inches(w)
            for fila in t.rows:
                for celda, w in zip(fila.cells, anchos):
                    celda.width = Inches(w)
        doc.add_paragraph().alignment = WD_ALIGN_PARAGRAPH.LEFT
