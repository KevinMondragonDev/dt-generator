"""Recuperador léxico BM25 en memoria. Sin dependencias; ideal para equipos modestos."""
import math
from collections import Counter

from dtgen.dominio.texto import tokens


class RecuperadorBM25:
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.indexar([])

    def indexar(self, fragmentos: list[str]) -> None:
        self.docs = list(fragmentos)
        self.tf = [Counter(tokens(d)) for d in self.docs]
        self.largos = [sum(t.values()) for t in self.tf]
        self.promedio = sum(self.largos) / max(len(self.docs), 1)
        df = Counter(w for t in self.tf for w in t)
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def buscar(self, consulta: str, k: int) -> list[str]:
        q = tokens(consulta)
        puntajes = []
        for i, tf in enumerate(self.tf):
            s = sum(self.idf[w] * tf[w] * (self.k1 + 1) /
                    (tf[w] + self.k1 * (1 - self.b + self.b * self.largos[i] / self.promedio))
                    for w in q if w in tf)
            puntajes.append((s, i))
        return [self.docs[i] for s, i in sorted(puntajes, reverse=True)[:k] if s > 0]
