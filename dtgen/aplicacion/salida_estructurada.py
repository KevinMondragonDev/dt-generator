"""Salida estructurada: JSON Schema + validación + reintentos con retroalimentación.

Es lógica de aplicación (no de transporte): funciona igual con Ollama, LM Studio o NVIDIA.
"""
import re
import time
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .puertos import ModeloChat

T = TypeVar("T", bound=BaseModel)


class ErrorSalidaLLM(RuntimeError):
    pass


def esquema_plano(modelo: type[BaseModel]) -> dict:
    """JSON Schema sin $ref/$defs: algunos backends lo convierten mejor a gramática."""
    schema = modelo.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolver(nodo):
        if isinstance(nodo, dict):
            if "$ref" in nodo:
                return resolver(dict(defs[nodo["$ref"].split("/")[-1]]))
            return {k: resolver(v) for k, v in nodo.items()}
        if isinstance(nodo, list):
            return [resolver(x) for x in nodo]
        return nodo

    return resolver(schema)


def limpiar(raw: str) -> str:
    """Quita bloques <think> y cercas ``` que algunos modelos agregan."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()


class SalidaEstructurada:
    def __init__(self, chat: ModeloChat, modelos: dict[str, str], reintentos: int = 3):
        self.chat = chat
        self.modelos = modelos
        self.reintentos = max(1, reintentos)
        self.traza: list[dict] = []
        self.auditoria: list[dict] = []  # cada intento: prompt completo, respuesta cruda y error

    def generar(self, tarea: str, tipo_modelo: str, sistema: str, prompt: str, esquema: type[T]) -> T:
        modelo = self.modelos.get(tipo_modelo) or next(iter(self.modelos.values()))
        schema = esquema_plano(esquema)
        mensajes = [{"role": "system", "content": sistema}, {"role": "user", "content": prompt}]
        inicio, error = time.time(), ""
        for intento in range(1, self.reintentos + 1):
            t0 = time.time()
            raw = self.chat.chat(tarea, modelo, mensajes, schema)
            registro = {"tarea": tarea, "intento": intento, "modelo": modelo,
                        "segundos": round(time.time() - t0, 2), "mensajes": list(mensajes), "respuesta": raw}
            self.auditoria.append(registro)
            try:
                resultado = esquema.model_validate_json(limpiar(raw))
                self._registrar(tarea, modelo, intento, inicio, "ok")
                return resultado
            except ValidationError as e:
                # El modelo ve SU respuesta y el error exacto: muy efectivo con modelos pequeños.
                error = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'raíz'}: {x['msg']}" for x in e.errors()[:5])
                registro["error"] = error
                mensajes += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": f"Tu respuesta no cumple el esquema: {error}. "
                                                "Corrígela y responde SOLO el JSON."},
                ]
        self._registrar(tarea, modelo, self.reintentos, inicio, f"fallo: {error}")
        raise ErrorSalidaLLM(f"{tarea}: sin respuesta válida tras {self.reintentos} intentos ({error})")

    def _registrar(self, tarea, modelo, intentos, inicio, estado):
        self.traza.append({"tarea": tarea, "modelo": modelo, "intentos": intentos,
                           "segundos": round(time.time() - inicio, 2), "estado": estado})
