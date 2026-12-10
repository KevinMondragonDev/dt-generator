"""Lector de documentos de entrada: Markdown, texto, PDF y Word."""
import io
from pathlib import PurePath


class LectorDocumentos:
    extensiones = (".md", ".txt", ".pdf", ".docx")

    def leer(self, nombre_archivo: str, contenido: bytes) -> str:
        ext = PurePath(nombre_archivo).suffix.lower()
        if ext in (".md", ".txt"):
            return contenido.decode("utf-8", errors="replace")
        if ext == ".pdf":
            from pypdf import PdfReader
            paginas = PdfReader(io.BytesIO(contenido)).pages
            return "\n\n".join(p.extract_text() or "" for p in paginas)
        if ext == ".docx":
            from docx import Document
            doc = Document(io.BytesIO(contenido))
            partes = []
            for p in doc.paragraphs:
                if not p.text.strip():
                    continue
                nivel = p.style.name.replace("Heading ", "") if p.style.name.startswith("Heading") else ""
                partes.append(("#" * int(nivel) + " " if nivel.isdigit() else "") + p.text)
            for tabla in doc.tables:
                partes += [" | ".join(c.text for c in fila.cells) for fila in tabla.rows]
            return "\n\n".join(partes)
        raise ValueError(f"Formato no soportado: {ext}")
