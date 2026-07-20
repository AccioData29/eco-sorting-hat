import requests
from pathlib import Path

# 1. Tu ruta de Google Drive
carpeta = Path(r"G:\Mi unidad\dataset_botellas_limpio")

# 2. Lista de todas las extensiones de imagen posibles
EXTENSIONES_IMAGEN = {'.jpg', '.jpeg', '.png', '.jfif', '.webp', '.bmp', '.tiff'}

# 3. Validar si la carpeta existe
if not carpeta.exists():
    print(f"Error: No se pudo encontrar la ruta {carpeta}. Verifica que Google Drive esté conectado.")
else:
    # 4. Recorrer todos los archivos dentro de la carpeta
    for archivo in carpeta.iterdir():
        if archivo.is_file() and archivo.suffix.lower() in EXTENSIONES_IMAGEN:
            try:
                # Quitamos el punto de la extensión (ej: '.jpg' pasa a 'jpg')
                ext_limpia = archivo.suffix.lower().replace('.', '')
                
                with open(archivo, "rb") as f:
                    respuesta = requests.post(
                        "http://localhost:8000/classify",
                        files={"file": (archivo.name, f, f"image/{ext_limpia}")}
                    )
                
                if respuesta.status_code == 200:
                    resultado = respuesta.json()
                    print(f"{archivo.name:<40} → {resultado['label_es']:<18} ({resultado['confidence']:.1%})")
                else:
                    print(f"Error con {archivo.name}: El servidor respondió con código {respuesta.status_code}")
                    
            except Exception as e:
                print(f"No se pudo procesar el archivo {archivo.name}. Error: {e}")