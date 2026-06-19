import os
import shutil
import numpy as np
from PIL import Image
from tqdm import tqdm

# =====================================================================
# CONFIGURACIÓN DE RUTAS LOCALES DE GOOGLE DRIVE
# =====================================================================
CARPETA_ORIGINAL = r"G:\.shortcut-targets-by-id\11XazcZ2EK_LWuuzRTU2Nxi_Wd4H2l-EY\dataset botellas"
CARPETA_FUNCIONALES = r"G:\Mi unidad\dataset_botellas_limpio"

# Cambia a False cuando quieras procesar las 16.000 imágenes de golpe
MODO_PRUEBA = False  
LIMITE_PRUEBA = 100  
# =====================================================================

if os.path.exists(CARPETA_FUNCIONALES):
    shutil.rmtree(CARPETA_FUNCIONALES)
os.makedirs(CARPETA_FUNCIONALES, exist_ok=True)

copiadas = 0
descartadas = 0

print("==================================================")
print("   FILTRADO MATRICIAL POR COLOR Y TEXTURA REAL    ")
print("==================================================")

archivos = [f for f in os.listdir(CARPETA_ORIGINAL) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.webp'))]

if MODO_PRUEBA:
    archivos = archivos[:LIMITE_PRUEBA]

for archivo in tqdm(archivos, desc="Analizando Dataset", unit="img"):
    ruta_origen = os.path.join(CARPETA_ORIGINAL, archivo)
    ruta_destino = os.path.join(CARPETA_FUNCIONALES, archivo)
    
    try:
        with Image.open(ruta_origen) as img:
            # 1. Ignorar el 20% superior para remover el foco de luz directo que engaña
            ancho, alto = img.size
            img_util = img.crop((0, int(alto * 0.20), ancho, alto))
            
            # Convertir a matriz numérica manteniendo los colores (RGB)
            datos_rgb = np.array(img_util, dtype=np.float32)
            
            # 2. FILTRO DE COLOR (Canales RGB)
            canal_r = datos_rgb[:,:,0]
            canal_g = datos_rgb[:,:,1]
            canal_b = datos_rgb[:,:,2]
            variacion_color = np.mean(np.abs(canal_r - canal_g) + np.abs(canal_g - canal_b))
            
            # 3. FILTRO DE TEXTURA Y NITIDEZ
            img_gris = img_util.convert('L')
            datos_gris = np.array(img_gris, dtype=np.float32)
            variacion_textura = np.std(datos_gris)
            
            # 4. NUEVO ESCUDO: Contraste de alta frecuencia (Bordes finos)
            # Evaluamos la diferencia entre píxeles vecinos para ver si hay objetos reales.
            # Los fondos difuminados y suaves dan valores bajísimos (menos de 2.0).
            diferencia_horizontal = np.mean(np.abs(datos_gris[:, 1:] - datos_gris[:, :-1]))
            
            # 5. CONDICIÓN DE DESCARTE MULTICAPA PERFECCIONADA
            # Si la imagen es muy suave (sin bordes reales/manos) O si cumple los parámetros de fondo liso
            if diferencia_horizontal < 2.2 or (variacion_color < 6.0 and variacion_textura < 15.0):
                descartadas += 1  # Se descarta la pared difuminada/vacía
            else:
                shutil.copy2(ruta_origen, ruta_destino)  # ¡Botella o mano real detectada!
                copiadas += 1
                
    except Exception:
        descartadas += 1


print("\n==================================================")
print("             ANÁLISIS DE PRUEBA TERMINADO         ")
print("==================================================")
print(f"✅ Conservadas (¡Efectivamente OK!): {copiadas}")
print(f"❌ Descartadas (Eliminadas con éxito): {descartadas}")
print("==================================================")
