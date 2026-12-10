"""Adaptador de entrada HTTP (FastAPI).

Ejecutar:  uvicorn dtgen.adaptadores.entrada.api.app:crear_app --factory --port 8000
Docs:      http://localhost:8000/docs
"""
import logging
import secrets
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dtgen.adaptadores.salida.cola import ColaLocal, ColaRedis
from dtgen.aplicacion.entrega import nombre_archivo
from dtgen.aplicacion.servicio_revision import ErrorConflicto, NoEncontrado, VistaDT
from dtgen.aplicacion.servicio_trabajos import ErrorValidacion
from dtgen.contenedor import Contenedor, construir
from dtgen.dominio.modelos import EstadoTrabajo
from dtgen.dominio.revision import ErrorRevision
from dtgen.registro import configurar_logs, id_peticion

ESTATICOS = Path(__file__).parent / "static"
log = logging.getLogger("dtgen")


# ---------- cuerpos de petición ----------
class ConVersion(BaseModel):
    version: int = Field(ge=1, description="Versión del DT que se está editando (bloqueo optimista)")


class CuerpoDecision(ConVersion):
    opcion: str = Field(max_length=80)
    justificacion: str = Field(max_length=1000)


class CuerpoContexto(ConVersion):
    contiene_pii: bool | None = None
    datos_financieros: bool | None = None
    exposicion: Literal["internet", "interna"] | None = None
    criticidad: Literal["alta", "media", "baja"] | None = None
    usuarios_concurrentes: int | None = Field(None, ge=0, le=100_000_000)


class CuerpoInfra(ConVersion):
    bloque: str | None = Field(None, max_length=18, pattern=r"^$|^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$")
    region: str | None = Field(None, max_length=60)
    region_dr: str | None = Field(None, max_length=60)


class CuerpoNota(ConVersion):
    nota: str = Field(max_length=1000)


class CuerpoPorConfirmar(ConVersion):
    accion: Literal["incluir", "descartar"]
    tipo: Literal["funcional", "no_funcional"] = "funcional"
    componentes: list[str] = Field(default_factory=list, max_length=20)


class CuerpoCobertura(ConVersion):
    componentes: list[str] = Field(min_length=1, max_length=20)


class CuerpoPregunta(ConVersion):
    respuesta: str = Field("", max_length=2000)
    diferir: bool = False


def _vista(v: VistaDT) -> dict:
    return {"dt": v.dt.a_dict(), "puertas": [asdict(p) for p in v.puertas], "aprobable": v.aprobable}


def _adjunto(nombre: str) -> dict[str, str]:
    """Content-Disposition seguro con tildes (RFC 6266/5987): ASCII de respaldo + nombre UTF-8."""
    from urllib.parse import quote
    ascii_ = nombre.encode("ascii", "ignore").decode() or "archivo"
    return {"Content-Disposition": f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{quote(nombre)}"}

def crear_app(contenedor: Contenedor | None = None, preparar: bool = True) -> FastAPI:
    configurar_logs()
    c = contenedor or construir()

    @asynccontextmanager
    async def ciclo_vida(app: FastAPI):
        if isinstance(c.cola, ColaLocal):
            if preparar:
                c.cola.ejecutor.submit(c.preparar)  # indexa el RAG en segundo plano
            for t in c.trabajos.listar():  # reanuda trabajos interrumpidos por un reinicio
                if t.estado in (EstadoTrabajo.PENDIENTE.value, EstadoTrabajo.PROCESANDO.value):
                    c.cola.encolar(t.id)
        yield
        if isinstance(c.cola, ColaLocal):
            c.cola.cerrar()

    app = FastAPI(title="Generador de Diseños Técnicos", version="2.0.0", lifespan=ciclo_vida)
    app.state.contenedor = c
    encabezado = APIKeyHeader(name="X-API-Key", auto_error=False)

    def autenticar(clave: str | None = Depends(encabezado)):
        esperada = c.ajustes.api_key
        if esperada and not (clave and secrets.compare_digest(clave, esperada)):
            raise HTTPException(401, "API key inválida o ausente (cabecera X-API-Key)")

    def autor(x_usuario: str | None = Header(None, max_length=80)) -> str:
        # Con SSO corporativo, el autor saldría del token OIDC (ver README: escalado global)
        return x_usuario or "anónimo"

    @app.middleware("http")
    async def middleware(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        id_peticion.set(rid)
        r = await call_next(request)
        r.headers["X-Request-ID"] = rid
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("X-Frame-Options", "DENY")
        r.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/docs"):
            r.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:")
        return r

    @app.exception_handler(ErrorRevision)
    async def _revision(_, e: ErrorRevision):
        return JSONResponse({"detail": str(e)}, status_code=422)

    @app.exception_handler(ErrorConflicto)
    async def _conflicto(_, e: ErrorConflicto):
        return JSONResponse({"detail": str(e)}, status_code=409)

    @app.exception_handler(NoEncontrado)
    async def _no_encontrado(_, e: NoEncontrado):
        return JSONResponse({"detail": "DT no encontrado"}, status_code=404)

    # ---------- sistema ----------
    @app.get("/salud", tags=["sistema"])
    def salud():
        a = c.ajustes
        return {"estado": "ok", "llm": a.llm_backend, "modelos": a.modelos(), "recuperador": a.recuperador,
                "cola": a.cola}

    @app.get("/metricas", tags=["sistema"], response_class=PlainTextResponse)
    def metricas():
        """Formato Prometheus. Se calcula desde el repositorio: válido con N workers."""
        ts = c.trabajos.listar()
        lineas = ["# TYPE dtgen_trabajos gauge"]
        for e in EstadoTrabajo:
            lineas.append(f'dtgen_trabajos{{estado="{e.value}"}} {sum(1 for t in ts if t.estado == e.value)}')
        lineas.append("# TYPE dtgen_dts gauge")
        for e in ("en_revision", "aprobado"):
            lineas.append(f'dtgen_dts{{estado="{e}"}} {sum(1 for t in ts if t.estado_dt == e)}')
        hechos = [t for t in ts if t.estado == EstadoTrabajo.COMPLETADO.value]
        lineas += [
            "# TYPE dtgen_generacion_segundos summary",
            f"dtgen_generacion_segundos_sum {sum(t.duracion_s for t in hechos):.1f}",
            f"dtgen_generacion_segundos_count {len(hechos)}",
            f"dtgen_llm_llamadas_total {sum(t.llamadas_llm for t in hechos)}",
            f"dtgen_llm_reintentos_total {sum(t.reintentos_llm for t in hechos)}",
            f"dtgen_alertas_abiertas {sum(t.alertas_abiertas for t in hechos)}",
            f"dtgen_confianza_promedio {sum(t.confianza or 0 for t in hechos) / max(len(hechos), 1):.1f}",
        ]
        if isinstance(c.cola, ColaRedis):
            lineas.append(f"dtgen_cola_pendientes {c.cola.pendientes()}")
        return "\n".join(lineas) + "\n"

    @app.get("/catalogo", dependencies=[Depends(autenticar)], tags=["revision"])
    def catalogo():
        return [{"clave": d.clave, "pregunta": d.pregunta, "opciones": d.opciones} for d in c.revision.catalogo()]

    # ---------- trabajos ----------
    @app.post("/dts", status_code=202, dependencies=[Depends(autenticar)], tags=["dts"])
    async def crear(archivo: UploadFile = File(...), nombre: str | None = Form(None, max_length=120)):
        """Sube un documento (.md, .txt, .pdf, .docx) y encola la generación del DT."""
        contenido = await archivo.read(c.trabajos.max_bytes + 1)
        try:
            t = c.trabajos.solicitar(archivo.filename or "", contenido, nombre)
        except ErrorValidacion as e:
            raise HTTPException(422, str(e))
        return asdict(t)

    @app.get("/dts", dependencies=[Depends(autenticar)], tags=["dts"])
    def listar():
        return [asdict(t) for t in c.trabajos.listar()]

    @app.get("/dts/{id_trabajo}", dependencies=[Depends(autenticar)], tags=["dts"])
    def obtener(id_trabajo: str):
        t = c.trabajos.obtener(id_trabajo)
        if not t:
            raise HTTPException(404, "Trabajo no encontrado")
        return asdict(t)

    @app.post("/dts/{id_trabajo}/reintentar", dependencies=[Depends(autenticar)], tags=["dts"])
    def reintentar(id_trabajo: str):
        try:
            return asdict(c.trabajos.reintentar(id_trabajo))
        except KeyError:
            raise HTTPException(404, "Trabajo no encontrado")
        except ErrorValidacion as e:
            raise HTTPException(409, str(e))

    @app.get("/dts/{id_trabajo}/resultado.{formato}", dependencies=[Depends(autenticar)], tags=["dts"])
    def resultado(id_trabajo: str, formato: str):
        """Descarga el DT en `md`, `docx` o `json`, o la auditoría de llamadas al LLM en `jsonl`."""
        r = c.trabajos.descargar(id_trabajo, formato)
        if r is None:
            raise HTTPException(404, "Resultado no disponible")
        datos, tipo = r
        dt = c.revision.almacen.cargar(id_trabajo)
        nombre = f"DT_{nombre_archivo(dt.nombre)}_v{dt.version}" if dt else f"DT_{id_trabajo[:8]}"
        return Response(datos, media_type=tipo, headers=_adjunto(f"{nombre}.{formato}"))

    # ---------- entrega ----------
    def _dt(id_trabajo: str):
        dt = c.revision.almacen.cargar(id_trabajo)
        if dt is None:
            raise HTTPException(404, "DT no disponible")
        return dt

    @app.get("/dts/{id_trabajo}/paquete.zip", dependencies=[Depends(autenticar)], tags=["entrega"])
    def paquete(id_trabajo: str):
        """Paquete de entrega: DT (Word, MD, JSON), diagramas (SVG, PNG, Mermaid), presentación (PPTX),
        trazabilidad (CSV), auditoría, informe de revisión final y manifiesto SHA-256."""
        p = c.entrega.paquete(id_trabajo, _dt(id_trabajo))
        return Response(p.contenido, media_type="application/zip", headers=_adjunto(p.nombre))

    @app.get("/dts/{id_trabajo}/diagramas/{clave}.{formato}", dependencies=[Depends(autenticar)], tags=["entrega"])
    def diagrama(id_trabajo: str, clave: Literal["contexto", "componentes", "despliegue", "infraestructura"],
                 formato: Literal["svg", "png", "mmd"], descargar: bool = False):
        dt = _dt(id_trabajo)
        r = c.entrega.diagrama(dt, clave, formato)
        if r is None:
            raise HTTPException(404, "Diagrama no disponible")
        cab = _adjunto(f"{clave}_{nombre_archivo(dt.nombre)}.{formato}") if descargar else {}
        return Response(r[0], media_type=r[1], headers=cab)

    # ---------- revisión ----------
    dep = [Depends(autenticar)]

    @app.get("/dts/{id_trabajo}/dt", dependencies=dep, tags=["revision"])
    def ver(id_trabajo: str):
        return _vista(c.revision.ver(id_trabajo))

    @app.put("/dts/{id_trabajo}/decisiones/{clave}", dependencies=dep, tags=["revision"])
    def cambiar_decision(id_trabajo: str, clave: str, b: CuerpoDecision, quien: str = Depends(autor)):
        return _vista(c.revision.cambiar_decision(id_trabajo, b.version, quien, clave, b.opcion, b.justificacion))

    @app.post("/dts/{id_trabajo}/decisiones/{clave}/confirmar", dependencies=dep, tags=["revision"])
    def confirmar_decision(id_trabajo: str, clave: str, b: ConVersion, quien: str = Depends(autor)):
        return _vista(c.revision.confirmar_decision(id_trabajo, b.version, quien, clave))

    @app.post("/dts/{id_trabajo}/decisiones/confirmar-todas", dependencies=dep, tags=["revision"])
    def confirmar_todas(id_trabajo: str, b: ConVersion, quien: str = Depends(autor)):
        return _vista(c.revision.confirmar_todas(id_trabajo, b.version, quien))

    @app.patch("/dts/{id_trabajo}/contexto", dependencies=dep, tags=["revision"])
    def editar_contexto(id_trabajo: str, b: CuerpoContexto, quien: str = Depends(autor)):
        cambios = b.model_dump(exclude={"version"}, exclude_none=True)
        if not cambios:
            raise HTTPException(422, "Sin cambios")
        return _vista(c.revision.editar_contexto(id_trabajo, b.version, quien, cambios))

    @app.patch("/dts/{id_trabajo}/infraestructura", dependencies=dep, tags=["revision"])
    def editar_infraestructura(id_trabajo: str, b: CuerpoInfra, quien: str = Depends(autor)):
        """Fija el bloque CIDR asignado por el IPAM y/o las regiones (vacío = volver al valor propuesto)."""
        if b.bloque is None and b.region is None and b.region_dr is None:
            raise HTTPException(422, "Sin cambios")
        return _vista(c.revision.editar_infraestructura(id_trabajo, b.version, quien, b.bloque, b.region, b.region_dr))

    @app.post("/dts/{id_trabajo}/alertas/{indice}/resolver", dependencies=dep, tags=["revision"])
    def resolver_alerta(id_trabajo: str, indice: int, b: CuerpoNota, quien: str = Depends(autor)):
        return _vista(c.revision.resolver_alerta(id_trabajo, b.version, quien, indice, b.nota))

    @app.post("/dts/{id_trabajo}/por-confirmar/{indice}", dependencies=dep, tags=["revision"])
    def por_confirmar(id_trabajo: str, indice: int, b: CuerpoPorConfirmar, quien: str = Depends(autor)):
        return _vista(c.revision.resolver_por_confirmar(id_trabajo, b.version, quien, indice, b.accion,
                                                        b.tipo, b.componentes))

    @app.put("/dts/{id_trabajo}/requerimientos/{id_req}/cobertura", dependencies=dep, tags=["revision"])
    def cobertura(id_trabajo: str, id_req: str, b: CuerpoCobertura, quien: str = Depends(autor)):
        return _vista(c.revision.asignar_cobertura(id_trabajo, b.version, quien, id_req, b.componentes))

    @app.post("/dts/{id_trabajo}/preguntas/{indice}", dependencies=dep, tags=["revision"])
    def pregunta(id_trabajo: str, indice: int, b: CuerpoPregunta, quien: str = Depends(autor)):
        return _vista(c.revision.responder_pregunta(id_trabajo, b.version, quien, indice, b.respuesta, b.diferir))

    @app.post("/dts/{id_trabajo}/aprobar", dependencies=dep, tags=["revision"])
    def aprobar(id_trabajo: str, b: ConVersion, quien: str = Depends(autor)):
        return _vista(c.revision.aprobar(id_trabajo, b.version, quien))

    @app.post("/dts/{id_trabajo}/reabrir", dependencies=dep, tags=["revision"])
    def reabrir(id_trabajo: str, b: ConVersion, quien: str = Depends(autor)):
        return _vista(c.revision.reabrir(id_trabajo, b.version, quien))

    @app.get("/", include_in_schema=False)
    def inicio():
        return FileResponse(ESTATICOS / "index.html")

    app.mount("/static", StaticFiles(directory=ESTATICOS), name="static")
    return app
