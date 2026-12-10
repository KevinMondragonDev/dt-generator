"""Adaptador de entrada CLI.

  python -m dtgen.adaptadores.entrada.cli ejemplos/portal_creditos.md
  python -m dtgen.adaptadores.entrada.cli ejemplos/portal_creditos.md --simulado --salida salida/
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Genera un Diseño Técnico desde un documento de requerimientos")
    ap.add_argument("entrada", type=Path)
    ap.add_argument("--nombre")
    ap.add_argument("--salida", type=Path, default=Path("salida"))
    ap.add_argument("--simulado", action="store_true", help="LLM simulado (no requiere Ollama)")
    args = ap.parse_args(argv)

    if args.simulado:
        os.environ["DTGEN_LLM_BACKEND"] = "simulado"
    from dtgen.adaptadores.salida.lectores.documentos import LectorDocumentos
    from dtgen.adaptadores.salida.render.markdown import RenderizadorMarkdown
    from dtgen.contenedor import construir

    c = construir()
    texto = LectorDocumentos().leer(args.entrada.name, args.entrada.read_bytes())
    nombre = args.nombre or texto.splitlines()[0].lstrip("# ").split(":")[-1].strip()
    a = c.ajustes
    print(f"Generando DT de '{nombre}' · LLM={a.llm_backend} ({a.modelo_decision}) · RAG={a.recuperador}")

    c.preparar(intentos=3, espera=2)
    inicio = time.time()
    ejecucion = c.generador.ejecutar_con_auditoria(nombre, texto, progreso=lambda p: print(f"  {p}"))
    dt = ejecucion.dt

    args.salida.mkdir(parents=True, exist_ok=True)
    base = args.salida / f"DT_{args.entrada.stem}"
    # primero lo valioso (JSON + auditoría): si el render fallara, la generación no se pierde
    base.with_suffix(".json").write_text(json.dumps(dt.a_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    base.with_suffix(".llamadas.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in ejecucion.auditoria), encoding="utf-8")
    base.with_suffix(".md").write_text(RenderizadorMarkdown().renderizar(dt), encoding="utf-8")

    reintentos = sum(t["intentos"] - 1 for t in dt.traza_llm)
    print(f"\n✔ {time.time() - inicio:.1f}s · {len(dt.traza_llm)} llamadas · {reintentos} corrección(es) · "
          f"reglas: {len(dt.reglas.aplicadas)} · sin cubrir: {dt.sin_cubrir or 'ninguno'}")
    print(f"  Confianza: {dt.confianza}/100 · {len(dt.alertas)} alerta(s) de verificación")
    for a in dt.alertas:
        print(f"   [{a.severidad}] {a.tipo}: {a.mensaje}")
    print(f"  {base.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
