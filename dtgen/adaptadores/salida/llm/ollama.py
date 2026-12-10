"""Adaptadores Ollama: chat con JSON Schema (`format`) y embeddings (`/api/embed`)."""
import httpx


class OllamaChat:
    def __init__(self, url: str, temperatura: float = 0.1, num_ctx: int = 6144,
                 think: bool | None = False, timeout: float = 900, num_gpu: int | None = None):
        self.url = url.rstrip("/")
        self.opciones = {"temperature": temperatura, "num_ctx": num_ctx}
        if num_gpu is not None:
            self.opciones["num_gpu"] = num_gpu  # 0 = solo CPU (simula un equipo sin GPU dedicada)
        self.think = think
        self.cliente = httpx.Client(timeout=timeout)

    def chat(self, tarea: str, modelo: str, mensajes: list[dict], esquema: dict) -> str:
        cuerpo = {"model": modelo, "messages": mensajes, "format": esquema,
                  "stream": False, "options": self.opciones}
        if self.think is not None:
            cuerpo["think"] = self.think  # Qwen3: False = sin "pensamiento", mucho más rápido en CPU
        r = self.cliente.post(f"{self.url}/api/chat", json=cuerpo)
        if r.status_code >= 400 and "think" in r.text and "think" in cuerpo:
            cuerpo.pop("think")  # modelos que no soportan el parámetro
            r = self.cliente.post(f"{self.url}/api/chat", json=cuerpo)
        r.raise_for_status()
        return r.json()["message"]["content"]


class OllamaEmbeddings:
    def __init__(self, url: str, modelo: str = "bge-m3", timeout: float = 300, lote: int = 32):
        self.url, self.modelo, self.lote = url.rstrip("/"), modelo, lote
        self.cliente = httpx.Client(timeout=timeout)

    def vectorizar(self, textos: list[str]) -> list[list[float]]:
        vectores: list[list[float]] = []
        for i in range(0, len(textos), self.lote):
            r = self.cliente.post(f"{self.url}/api/embed", json={"model": self.modelo, "input": textos[i:i + self.lote]})
            r.raise_for_status()
            vectores += r.json()["embeddings"]
        return vectores
