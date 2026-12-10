"""Logs estructurados (JSON) con id de petición, listos para Loki/ELK/CloudWatch."""
import contextvars
import json
import logging
import os
from datetime import datetime, timezone

id_peticion: contextvars.ContextVar[str] = contextvars.ContextVar("id_peticion", default="-")


class FormatoJSON(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        datos = {"ts": datetime.fromtimestamp(r.created, timezone.utc).isoformat(timespec="milliseconds"),
                 "nivel": r.levelname, "logger": r.name, "msg": r.getMessage(), "peticion": id_peticion.get()}
        if r.exc_info:
            datos["error"] = self.formatException(r.exc_info)
        return json.dumps(datos, ensure_ascii=False)


def configurar_logs() -> None:
    raiz = logging.getLogger()
    if getattr(raiz, "_dtgen", False):
        return
    h = logging.StreamHandler()
    if os.environ.get("DTGEN_LOG_JSON", "false").lower() in ("1", "true", "si"):
        h.setFormatter(FormatoJSON())
    else:
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    raiz.handlers = [h]
    raiz.setLevel(os.environ.get("DTGEN_LOG_NIVEL", "INFO"))
    raiz._dtgen = True
