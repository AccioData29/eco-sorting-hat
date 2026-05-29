import requests
from pathlib import Path

carpeta = Path("capturas")

for imagen in carpeta.glob("*.jfif"):
    with open(imagen, "rb") as f:
        respuesta = requests.post(
            "http://localhost:8000/classify",
            files={"file": (imagen.name, f, "image/jpeg")}
        )
    resultado = respuesta.json()
    print(f"{imagen.name:<40} → {resultado['label_es']:<18} ({resultado['confidence']:.1%})")