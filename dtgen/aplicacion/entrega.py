"""Caso de uso: revisión final y paquete de entrega para presentar el proyecto.

El paquete (.zip) reúne el DT (Word, Markdown, JSON), los diagramas (SVG, PNG, Mermaid), la presentación
(PowerPoint), la trazabilidad en CSV, la auditoría de la IA, un informe de revisión final (LEEME.md) y un
manifiesto SHA-256 para comprobar que nada se alteró después de la aprobación.
"""
import csv
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass

from dtgen.dominio import infraestructura as I
from dtgen.dominio.diagramas import Diagrama, diagramas_del_dt
from dtgen.dominio.modelos import DisenoTecnico
from dtgen.dominio.revision import datos_aprobacion, evaluar_puertas

from .puertos import Exportador, RenderDiagramas

FORMATOS_DIAGRAMA = {"svg": "image/svg+xml", "png": "image/png", "mmd": "text/plain; charset=utf-8"}


@dataclass
class Paquete:
    contenido: bytes
    nombre: str
    archivos: list[str]


def nombre_archivo(texto: str, max_len: int = 60) -> str:
    """Nombre seguro y legible: letras (con tildes), números y guiones bajos."""
    limpio = re.sub(r"[^\w]+", "_", texto, flags=re.UNICODE).strip("_")
    return (limpio or "DT")[:max_len]


class ServicioEntrega:
    def __init__(self, almacen, render: RenderDiagramas, exportadores: dict[str, Exportador]):
        self.almacen, self.render, self.exportadores = almacen, render, exportadores

    # ---------- diagramas individuales ----------
    def diagramas(self, dt: DisenoTecnico) -> dict[str, Diagrama]:
        return {d.clave: d for d in diagramas_del_dt(dt)}

    def diagrama(self, dt: DisenoTecnico, clave: str, formato: str) -> tuple[bytes, str] | None:
        d = self.diagramas(dt).get(clave)
        if not d or formato not in FORMATOS_DIAGRAMA:
            return None
        datos = {"svg": lambda: self.render.svg(d).encode("utf-8"), "png": lambda: self.render.png(d),
                 "mmd": lambda: d.a_mermaid().encode("utf-8")}[formato]()
        return datos, FORMATOS_DIAGRAMA[formato]

    # ---------- paquete completo ----------
    def paquete(self, id_trabajo: str, dt: DisenoTecnico) -> Paquete:
        base = nombre_archivo(dt.nombre)
        raiz = f"DT_{base}_v{dt.version}" + ("" if dt.estado == "aprobado" else "_BORRADOR")
        archivos: dict[str, bytes] = {}

        for ext in ("docx", "md"):
            if ext in self.exportadores:
                archivos[f"01_Diseno_Tecnico/DT_{base}.{ext}"] = self.exportadores[ext].exportar(dt)
        archivos[f"01_Diseno_Tecnico/DT_{base}.json"] = json.dumps(dt.a_dict(), ensure_ascii=False, indent=2).encode()

        for i, d in enumerate(self.diagramas(dt).values(), 1):
            prefijo = f"02_Diagramas/{i}_{d.clave}"
            archivos[f"{prefijo}.svg"] = self.render.svg(d).encode("utf-8")
            archivos[f"{prefijo}.png"] = self.render.png(d)
            archivos[f"{prefijo}.mmd"] = d.a_mermaid().encode("utf-8")

        if "pptx" in self.exportadores:
            archivos[f"03_Presentacion/Presentacion_{base}.pptx"] = self.exportadores["pptx"].exportar(dt)

        archivos["04_Trazabilidad/requerimientos.csv"] = _csv(
            ["ID", "Tipo", "Descripción", "Origen", "Componentes"],
            [[r.id, r.tipo, r.descripcion, r.origen, "; ".join(dt.trazabilidad.get(r.id, []))] for r in dt.requerimientos])
        archivos["04_Trazabilidad/componentes.csv"] = _csv(
            ["Componente", "Tipo", "Responsabilidad", "Cubre"],
            [[c.nombre, c.tipo, c.responsabilidad, "; ".join(c.cubre)] for c in dt.componentes])
        archivos["04_Trazabilidad/controles.csv"] = _csv(
            ["Categoría", "Control", "Regla que lo exige"],
            [[cat, i.valor, i.regla] for cat, items in dt.reglas.listas.items() for i in items])

        if dt.infraestructura.get("ambientes"):
            tablas = I.tablas(dt.infraestructura)
            archivos["06_Infraestructura/plan_infraestructura.json"] = json.dumps(
                dt.infraestructura, ensure_ascii=False, indent=2).encode()
            for clave in ("landing_zone", "subredes", "servicios", "flujos", "conectividad"):
                archivos[f"06_Infraestructura/{clave}.csv"] = _csv(*tablas[clave])
            for ruta, texto in I.archivos_iac(dt.infraestructura).items():
                archivos[f"06_Infraestructura/terraform/{ruta}"] = texto.encode("utf-8")

        auditoria = self.almacen.descargar(id_trabajo, "jsonl") if id_trabajo else None
        if auditoria:
            archivos["05_Auditoria/llamadas_llm.jsonl"] = auditoria[0]
        archivos["05_Auditoria/historial.json"] = json.dumps(dt.historial, ensure_ascii=False, indent=2).encode()

        archivos["LEEME.md"] = informe_revision(dt, sorted(archivos)).encode("utf-8")
        manifiesto = "".join(f"{hashlib.sha256(v).hexdigest()}  {k}\n" for k, v in sorted(archivos.items()))
        archivos["MANIFIESTO.sha256"] = manifiesto.encode()

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for ruta, datos in archivos.items():
                z.writestr(f"{raiz}/{ruta}", datos)
        return Paquete(buf.getvalue(), f"{raiz}.zip", sorted(archivos))


def _csv(encabezados: list[str], filas: list[list[str]]) -> bytes:
    s = io.StringIO()
    w = csv.writer(s, delimiter=";")  # ';' abre bien en Excel con configuración regional en español
    w.writerow(encabezados)
    w.writerows(filas)
    return ("﻿" + s.getvalue()).encode("utf-8")  # BOM: Excel detecta UTF-8 (tildes)


def _c(texto) -> str:
    """Celda de tabla Markdown segura."""
    return str(texto).replace("|", "\\|").replace("\n", " ")


def informe_revision(dt: DisenoTecnico, archivos: list[str]) -> str:
    """Informe de revisión final: qué se revisó, quién aprobó y qué contiene el paquete."""
    ap = datos_aprobacion(dt)
    puertas = evaluar_puertas(dt)
    ok = sum(p.ok for p in puertas)
    L = [f"# Paquete de entrega: {dt.nombre}", ""]
    if ap:
        L += [f"**Estado: APROBADO** por **{ap['autor']}** el {ap['fecha'][:16].replace('T', ' ')} (versión {dt.version}).", ""]
    else:
        L += ["> **BORRADOR.** Este paquete no está aprobado: "
              f"{len(puertas) - ok} puerta(s) de calidad pendiente(s). No debe usarse para construir.", ""]

    L += ["## 1. Revisión final", "", "| Puerta de calidad | Resultado | Detalle |", "|---|---|---|"]
    L += [f"| {_c(p.nombre)} | {'✔' if p.ok else '✘'} | {_c(p.detalle)} |" for p in puertas]

    ia = sum(1 for d in dt.decisiones if d.origen != "arquitecto")
    L += ["", "## 2. Resumen de la revisión humana", "",
          f"- **Requerimientos:** {len(dt.requerimientos)} verificados contra el documento "
          f"({sum(1 for r in dt.requerimientos if r.origen == 'arquitecto')} agregados por arquitectura), "
          f"trazabilidad {len(dt.requerimientos) - len(dt.sin_cubrir)}/{len(dt.requerimientos)}.",
          f"- **Decisiones:** {len(dt.decisiones)} ({ia} propuestas por la IA y confirmadas, "
          f"{len(dt.decisiones) - ia} cambiadas por arquitectura).",
          f"- **Alertas de verificación:** {sum(a.resuelta for a in dt.alertas)}/{len(dt.alertas)} resueltas.",
          f"- **Preguntas de negocio:** {sum(p.estado == 'respondida' for p in dt.preguntas)} respondidas, "
          f"{sum(p.estado == 'diferida' for p in dt.preguntas)} diferidas, "
          f"{sum(p.estado == 'abierta' for p in dt.preguntas)} abiertas.",
          f"- **Controles de seguridad:** {len(dt.reglas.listas.get('seguridad', []))} · "
          f"plataforma: {dt.reglas.valor('plataforma_base', '—')} · "
          f"deploy: {dt.reglas.valor('estrategia_deploy', '—')} · "
          f"RTO/RPO: {dt.reglas.valor('rto', '—')}/{dt.reglas.valor('rpo', '—')}.",
          f"- **Índice de confianza de la generación (IA):** {dt.confianza}/100.", ""]

    diferidas = [p for p in dt.preguntas if p.estado != "respondida"]
    if diferidas:
        L += ["### Pendientes que se llevan a construcción", ""]
        L += [f"- ({p.estado}) {p.texto}" for p in diferidas]
        L.append("")
    resueltas = [a for a in dt.alertas if a.resuelta]
    if resueltas:
        L += ["### Cómo se resolvieron las alertas", ""]
        L += [f"- [{a.severidad}] {a.mensaje} → {a.nota}" for a in resueltas]
        L.append("")

    L += ["## 3. Contenido del paquete", "",
          "| Carpeta | Para qué sirve |", "|---|---|",
          "| `01_Diseno_Tecnico` | El DT completo: Word (para circular y firmar), Markdown y JSON |",
          "| `02_Diagramas` | Contexto (C4), componentes, despliegue y red de producción en SVG (editable), PNG y Mermaid |",
          "| `03_Presentacion` | Presentación ejecutiva en PowerPoint para exponer el proyecto |",
          "| `04_Trazabilidad` | Requerimientos, componentes y controles en CSV (Excel) |",
          "| `05_Auditoria` | Llamadas a la IA (prompts y respuestas) e historial de cambios |",
          "| `06_Infraestructura` | Plan de nube o centro de datos: cuentas/suscripciones/proyectos, workspaces, "
          "subredes, reglas de red y esqueleto de Terraform por ambiente |",
          "| `MANIFIESTO.sha256` | Huellas para verificar que ningún archivo se modificó |", "",
          "Archivos:", ""]
    L += [f"- `{a}`" for a in archivos if a != "LEEME.md"]
    L += ["", "Verificar integridad (Linux/macOS): `sha256sum -c MANIFIESTO.sha256` · "
          "Windows: `Get-FileHash -Algorithm SHA256 <archivo>`.", ""]
    L += ["## 4. Historial", "", "| Versión | Fecha | Autor | Acción |", "|---|---|---|---|"]
    L += [f"| {h.get('version')} | {str(h.get('fecha', ''))[:16].replace('T', ' ')} | {_c(h.get('autor', ''))} | {_c(h.get('accion', ''))} |"
          for h in dt.historial]
    return "\n".join(L) + "\n"
