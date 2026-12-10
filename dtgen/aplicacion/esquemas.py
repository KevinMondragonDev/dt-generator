"""Esquemas de salida de cada microtarea del LLM (DTOs de la capa de aplicación).

Regla de oro con modelos pequeños: JSON chico y valores cerrados (Literal/enum) siempre
que se pueda. El adaptador fuerza el esquema al generar, así que el formato no se rompe.
"""
from typing import Literal

from pydantic import BaseModel, Field, create_model

TipoComponente = Literal["frontend", "backend", "base_datos", "cola_mensajes", "integracion", "batch", "otro"]


class ReqExtraido(BaseModel):
    tipo: Literal["funcional", "no_funcional"]
    descripcion: str = Field(description="Una sola frase: 'El sistema debe...'")
    cita: str = Field(description="Frase COPIADA TEXTUALMENTE del fragmento que respalda el requerimiento")


class Extraccion(BaseModel):
    requerimientos: list[ReqExtraido]
    actores: list[str] = Field(description="Roles de personas o sistemas que usan la solución")
    entidades: list[str] = Field(description="Objetos de negocio: Cliente, Solicitud, Pago...")
    integraciones_externas: list[str] = Field(description="Sistemas externos con los que se conecta")


class ContextoDTO(BaseModel):
    contiene_pii: bool = Field(description="¿Maneja datos personales (nombre, documento, email, teléfono)?")
    datos_financieros: bool = Field(description="¿Maneja cuentas, tarjetas, montos o historial crediticio?")
    exposicion: Literal["internet", "interna"]
    criticidad: Literal["alta", "media", "baja"]
    usuarios_concurrentes: int = Field(ge=0, description="Usuarios simultáneos estimados en hora pico")
    justificacion: str = Field(description="Máximo 2 frases")


class Preguntas(BaseModel):
    preguntas: list[str] = Field(description="Dudas concretas para negocio; máximo 8")


class Resumen(BaseModel):
    resumen: str = Field(description="Un párrafo de 3 a 5 frases")


def esquema_decision(opciones: list[str]) -> type[BaseModel]:
    """'opcion' SOLO puede ser una del catálogo."""
    return create_model(
        "Decision",
        opcion=(Literal[tuple(opciones)], ...),
        justificacion=(str, Field(description="Máximo 2 frases citando IDs de requerimientos")),
    )


def esquema_componentes(ids_requerimientos: list[str]) -> type[BaseModel]:
    """'cubre' solo admite IDs reales: el modelo no puede inventar RF-99."""
    Componente = create_model(
        "Componente",
        nombre=(str, ...),
        tipo=(TipoComponente, ...),
        responsabilidad=(str, Field(description="Una frase")),
        cubre=(list[Literal[tuple(ids_requerimientos)]], Field(description="IDs de requerimientos que implementa")),
    )
    return create_model("Componentes", componentes=(list[Componente], ...))
