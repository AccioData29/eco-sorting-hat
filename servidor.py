"""
Servidor de clasificación de residuos
--------------------------------------
Recibe imágenes JPEG desde el ESP32-S3 por HTTP POST,
clasifica el tipo de residuo con un modelo ViT preentrenado
y devuelve el resultado en JSON.

Instalación:
    pip -m install fastapi uvicorn pillow torch transformers python-multipart

Ejecución:
    uvicorn -m servidor:app --host 0.0.0.0 --port 8000

La IP de esta PC es la que debes configurar en el ESP32-S3.
Para encontrarla: ipconfig (Windows) o ip a (Linux/Mac)
"""

import io
import os
import json
import logging
from datetime import datetime
from pathlib import Path

import torch
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import JSONResponse
from PIL import Image
from transformers import AutoModelForImageClassification, AutoImageProcessor

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------

MODEL_NAME = "tribber93/my-trash-classification"
CONFIDENCE_THRESHOLD = 0.65   # Por debajo de esto se pide reintento
MAX_REINTENTOS = 3             # Capturas máximas antes de reportar igual
SAVE_IMAGES = True             # Guardar imágenes para reentrenamiento futuro
IMAGES_DIR = Path("capturas")  # Carpeta donde se guardan

# Traducciones de etiquetas al español
LABELS_ES = {
    "cardboard": "Cartón",
    "glass":     "Vidrio",
    "metal":     "Metal",
    "paper":     "Papel",
    "plastic":   "Plástico",
    "trash":     "Basura general",
}

# Colores sugeridos para los LEDs RGB del display (R, G, B)
LABEL_COLORS = {
    "cardboard": (139, 90,  43),   # Café
    "glass":     (0,   200, 200),  # Cyan
    "metal":     (150, 150, 150),  # Gris
    "paper":     (255, 255, 255),  # Blanco
    "plastic":   (255, 165, 0),    # Naranja
    "trash":     (100, 100, 100),  # Gris oscuro
}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Cargar modelo al arrancar (solo una vez)
# ---------------------------------------------------------------------------

log.info(f"Cargando modelo {MODEL_NAME} ...")
processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
model     = AutoModelForImageClassification.from_pretrained(MODEL_NAME)
model.eval()
log.info("Modelo listo.")

IMAGES_DIR.mkdir(exist_ok=True)

# Contador de inferencias por sesión
stats = {"total": 0, "low_confidence": 0, "by_label": {}}

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(title="Clasificador de Residuos", version="1.0")


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def clasificar_imagen(image: Image.Image) -> dict:
    """Ejecuta la inferencia y devuelve label, confianza y top-3."""
    inputs = processor(image, return_tensors="pt")
    with torch.no_grad():
        outputs = model(**inputs)

    probs        = torch.softmax(outputs.logits, dim=-1)[0]
    predicted_id = torch.argmax(probs).item()
    confidence   = probs[predicted_id].item()
    label_en     = model.config.id2label[predicted_id]

    top3_indices = torch.topk(probs, 3).indices.tolist()
    top3 = [
        {
            "label_en":    model.config.id2label[i],
            "label_es":    LABELS_ES.get(model.config.id2label[i], model.config.id2label[i]),
            "confidence":  round(probs[i].item(), 4),
        }
        for i in top3_indices
    ]

    return {
        "label_en":   label_en,
        "label_es":   LABELS_ES.get(label_en, label_en),
        "confidence": round(confidence, 4),
        "color_rgb":  LABEL_COLORS.get(label_en, (128, 128, 128)),
        "top3":       top3,
    }


def guardar_imagen(image: Image.Image, label_en: str, confidence: float):
    """Guarda la imagen con su etiqueta y confianza en el nombre del archivo."""
    ts      = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    conf_str = f"{int(confidence * 100):02d}"
    filename = IMAGES_DIR / f"{label_en}_{conf_str}pct_{ts}.jpg"
    image.save(filename, "JPEG", quality=85)
    log.info(f"Imagen guardada: {filename}")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/")
def root():
    return {"status": "ok", "mensaje": "Servidor de clasificación de residuos activo"}


@app.get("/stats")
def get_stats():
    """Estadísticas de inferencias de la sesión actual."""
    return stats


@app.post("/classify")
async def classify(file: UploadFile = File(...)):
    """
    Recibe una imagen JPEG del ESP32-S3 y devuelve el tipo de residuo.

    Respuesta exitosa (confidence >= umbral):
        {
            "status": "ok",
            "label_es": "Plástico",
            "label_en": "plastic",
            "confidence": 0.91,
            "color_rgb": [255, 165, 0],
            "top3": [...]
        }

    Confianza baja (pedir reintento al ESP32):
        {
            "status": "low_confidence",
            "label_es": "Plástico",
            "confidence": 0.52,
            "mensaje": "Reposicionar objeto"
        }
    """
    # Validar tipo de archivo
    if file.content_type not in ("image/jpeg", "image/jpg", "image/png"):
        raise HTTPException(
            status_code=415,
            detail=f"Tipo de archivo no soportado: {file.content_type}. Usar JPEG o PNG."
        )

    # Leer y convertir a RGB
    try:
        contents = await file.read()
        image = Image.open(io.BytesIO(contents)).convert("RGB")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"No se pudo leer la imagen: {e}")

    # Inferencia
    resultado = clasificar_imagen(image)
    stats["total"] += 1
    stats["by_label"][resultado["label_en"]] = (
        stats["by_label"].get(resultado["label_en"], 0) + 1
    )

    log.info(
        f"Clasificado: {resultado['label_es']} "
        f"({resultado['confidence']:.1%}) "
        f"— archivo: {file.filename}"
    )

    # Guardar imagen si está habilitado
    if SAVE_IMAGES:
        guardar_imagen(image, resultado["label_en"], resultado["confidence"])

    # Confianza baja → pedir reintento
    if resultado["confidence"] < CONFIDENCE_THRESHOLD:
        stats["low_confidence"] += 1
        return JSONResponse({
            "status":     "low_confidence",
            "label_es":   resultado["label_es"],
            "label_en":   resultado["label_en"],
            "confidence": resultado["confidence"],
            "color_rgb":  resultado["color_rgb"],
            "top3":       resultado["top3"],
            "mensaje":    "Confianza baja — reposicionar o relanzar captura",
        })

    return JSONResponse({
        "status":     "ok",
        "label_es":   resultado["label_es"],
        "label_en":   resultado["label_en"],
        "confidence": resultado["confidence"],
        "color_rgb":  resultado["color_rgb"],
        "top3":       resultado["top3"],
    })


@app.post("/classify_multi")
async def classify_multi(files: list[UploadFile] = File(...)):
    """
    Recibe hasta 3 imágenes del mismo objeto (reintentos desde el ESP32)
    y devuelve la clasificación con mayor confianza entre todas.
    Útil para objetos difíciles como botellas plásticas transparentes.
    """
    if not files:
        raise HTTPException(status_code=400, detail="Se requiere al menos una imagen")

    mejores = []
    for file in files[:MAX_REINTENTOS]:
        try:
            contents = await file.read()
            image    = Image.open(io.BytesIO(contents)).convert("RGB")
            res      = clasificar_imagen(image)
            mejores.append(res)
            if SAVE_IMAGES:
                guardar_imagen(image, res["label_en"], res["confidence"])
        except Exception as e:
            log.warning(f"Error procesando {file.filename}: {e}")

    if not mejores:
        raise HTTPException(status_code=400, detail="No se pudo procesar ninguna imagen")

    # Seleccionar la de mayor confianza
    mejor = max(mejores, key=lambda r: r["confidence"])
    stats["total"] += len(mejores)

    log.info(
        f"classify_multi — mejor: {mejor['label_es']} "
        f"({mejor['confidence']:.1%}) de {len(mejores)} imágenes"
    )

    return JSONResponse({
        "status":        "ok",
        "label_es":      mejor["label_es"],
        "label_en":      mejor["label_en"],
        "confidence":    mejor["confidence"],
        "color_rgb":     mejor["color_rgb"],
        "top3":          mejor["top3"],
        "imagenes_eval": len(mejores),
    })
