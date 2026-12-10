"""Recuperador semántico: embeddings (bge-m3 vía Ollama) + Qdrant por API REST."""
import hashlib

import httpx

from dtgen.aplicacion.puertos import Embeddings


class RecuperadorQdrant:
    def __init__(self, url: str, embeddings: Embeddings, coleccion: str = "estandares", timeout: float = 60):
        self.url, self.embeddings, self.coleccion = url.rstrip("/"), embeddings, coleccion
        self.cliente = httpx.Client(timeout=timeout)

    def indexar(self, fragmentos: list[str]) -> None:
        if not fragmentos:
            return
        huella = hashlib.sha256("\n\x00".join(fragmentos).encode()).hexdigest()
        if self._huella_actual() == huella:
            return  # mismo conocimiento ya indexado: no se recalculan embeddings
        vectores = self.embeddings.vectorizar(fragmentos)
        base = f"{self.url}/collections/{self.coleccion}"
        self.cliente.delete(base)  # 404 si no existía: se ignora
        self._ok(self.cliente.put(base, json={"vectors": {"size": len(vectores[0]), "distance": "Cosine"}}))
        puntos = [{"id": i, "vector": v, "payload": {"texto": t, "huella": huella}}
                  for i, (t, v) in enumerate(zip(fragmentos, vectores))]
        self._ok(self.cliente.put(f"{base}/points", params={"wait": "true"}, json={"points": puntos}))

    def buscar(self, consulta: str, k: int) -> list[str]:
        vector = self.embeddings.vectorizar([consulta])[0]
        r = self._ok(self.cliente.post(f"{self.url}/collections/{self.coleccion}/points/search",
                                       json={"vector": vector, "limit": k, "with_payload": True}))
        return [p["payload"]["texto"] for p in r.json()["result"]]

    def _huella_actual(self) -> str | None:
        r = self.cliente.post(f"{self.url}/collections/{self.coleccion}/points/scroll",
                              json={"limit": 1, "with_payload": True})
        if r.status_code != 200 or not r.json()["result"]["points"]:
            return None
        return r.json()["result"]["points"][0]["payload"].get("huella")

    @staticmethod
    def _ok(r: httpx.Response) -> httpx.Response:
        r.raise_for_status()
        return r
