"""Llave entre la extensión y el servidor. `python servidor/llave.py` crea extension/llave.js."""
import json, secrets
from pathlib import Path
import usuarios


def llave():
    ruta = usuarios.DATOS / "llave-lector.txt"
    if not ruta.exists():
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(secrets.token_urlsafe(32))
    return ruta.read_text().strip()


if __name__ == "__main__":
    (Path(__file__).resolve().parent.parent / "extension" / "llave.js").write_text(f"const LLAVE = {json.dumps(llave())};\n")
    print("Listo: extension/llave.js")
