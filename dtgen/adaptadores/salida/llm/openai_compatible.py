"""Adaptador para cualquier API compatible con OpenAI.

Sirve para LM Studio (usa la iGPU AMD vía Vulkan), llama.cpp server, vLLM o la API de NVIDIA.
"""
import httpx


class OpenAICompatibleChat:
    def __init__(self, url: str, api_key: str = "", temperatura: float = 0.1, timeout: float = 900):
        self.url = url.rstrip("/")
        self.temperatura = temperatura
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.cliente = httpx.Client(timeout=timeout, headers=headers)

    def chat(self, tarea: str, modelo: str, mensajes: list[dict], esquema: dict) -> str:
        cuerpo = {
            "model": modelo,
            "messages": mensajes,
            "temperature": self.temperatura,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "salida", "strict": True, "schema": esquema}},
        }
        r = self.cliente.post(f"{self.url}/chat/completions", json=cuerpo)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
