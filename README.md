# Clasificador de Residuos — Guía de Instalación

Sistema de clasificación de residuos con ESP32-S3 + servidor Python.

---

## Componentes del sistema

```
[Sensor PIR] → [ESP32-S3 CAM] → WiFi → [PC con FastAPI] → [Modelo ViT]
                     ↓                         ↓
               [Cinta LEDs]            [JSON con resultado]
                     ↓                         ↓
               [Display TFT]  ←────────────────┘
```

---

## 1. Configurar el servidor Python (PC)

### Requisitos
- Python 3.10 o superior
- ~2 GB de RAM disponibles para el modelo

### Instalación
```bash
pip install fastapi uvicorn pillow torch transformers python-multipart
```

### Encontrar la IP de tu PC
- **Windows:** abrir CMD → `ipconfig` → buscar "Dirección IPv4"
- **Linux/Mac:** `ip a` o `ifconfig` → buscar la IP de la red local (ej. 192.168.1.xxx)

### Ejecutar el servidor
```bash
uvicorn servidor:app --host 0.0.0.0 --port 8000
```

La primera vez descarga el modelo (~330 MB). Las siguientes veces arranca en segundos.

### Verificar que funciona
Abrir en el navegador: `http://localhost:8000`
Deberías ver: `{"status": "ok", "mensaje": "Servidor de clasificación de residuos activo"}`

---

## 2. Configurar el ESP32-S3

### Librerías necesarias (Arduino IDE)
Instalar desde **Sketch → Include Library → Manage Libraries**:
- `TFT_eSPI` por Bodmer
- `ArduinoJson` por Benoit Blanchon

Board package:
- En **File → Preferences → Additional URLs** agregar:
  `https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json`
- Luego en **Tools → Board → Board Manager** instalar `esp32 by Espressif Systems`

### Editar el archivo .ino antes de subir

Abrir `esp32_clasificador.ino` y cambiar estas 3 líneas:

```cpp
const char* WIFI_SSID     = "TU_RED_WIFI";       // Nombre de tu WiFi
const char* WIFI_PASSWORD = "TU_CONTRASEÑA";     // Contraseña del WiFi
const char* SERVER_URL    = "http://192.168.1.100:8000/classify";
//                                  ↑ IP de la PC donde corre el servidor
```

### Configurar TFT_eSPI
En la carpeta de la librería TFT_eSPI, editar `User_Setup.h`:
- Descomentar el driver de tu display (ST7735, ILI9341, ST7789, etc.)
- Definir los pines SPI de tu display

### Conexiones físicas sugeridas

| Componente    | Pin ESP32-S3 |
|---------------|-------------|
| Sensor PIR    | GPIO 13     |
| Control LEDs  | GPIO 12 → Base de transistor NPN (BC547) → cinta LEDs |
| Display TFT   | Según User_Setup.h de TFT_eSPI |

> **Nota:** La cinta de LEDs NO va directa al GPIO. Usar un transistor NPN (BC547/2N2222)
> o un MOSFET de canal N entre el GPIO y la cinta para proteger el ESP32-S3.
> Circuito: GPIO 12 → Resistencia 1kΩ → Base BC547 → Colector a cinta LEDs (5V) → Emisor a GND.

---

## 3. Primer arranque y verificación

1. Iniciar el servidor: `uvicorn servidor:app --host 0.0.0.0 --port 8000`
2. Subir el código al ESP32-S3
3. Abrir el Monitor Serie (115200 baudios)
4. El display debe mostrar "Conectando WiFi..." y luego "Esperando residuo..."
5. Pasar la mano frente al sensor — debe encender los LEDs, capturar y mostrar resultado

### Probar el servidor manualmente (sin ESP32)
```bash
curl -X POST http://localhost:8000/classify \
  -F "file=@foto_botella.jpg"
```

### Ver estadísticas
```
http://localhost:8000/stats
```

### Ver imágenes guardadas
Las imágenes se guardan en la carpeta `capturas/` junto al servidor.
El nombre del archivo incluye la etiqueta y la confianza, por ejemplo:
`plastic_91pct_20240315_143022.jpg`

---

## 4. Ajustes para botellas plásticas transparentes

El sistema ya incluye reintentos automáticos, pero puedes mejorar la precisión:

- **Fondo negro** detrás y debajo del objeto (ya lo tienes en el prototipo)
- **Difusor en los LEDs:** poner papel vegetal o cinta difusora sobre la cinta de LEDs
  para evitar reflejos directos en superficies brillantes
- **Ajustar el umbral:** en `servidor.py` cambiar `CONFIDENCE_THRESHOLD = 0.65`
  a un valor menor (ej. 0.55) si el plástico nunca supera el umbral
- **Captura múltiple:** cambiar `SERVER_URL` en el .ino a `…/classify_multi`
  y enviar 2-3 fotos seguidas — el servidor elige la de mayor confianza

---

## 5. Categorías detectadas

| Etiqueta en display | En inglés  | Color sugerido |
|--------------------|------------|---------------|
| Cartón             | cardboard  | Café          |
| Vidrio             | glass      | Cyan          |
| Metal              | metal      | Gris          |
| Papel              | paper      | Blanco        |
| Plástico           | plastic    | Naranja       |
| Basura general     | trash      | Gris oscuro   |

---

## 6. Para la implementación en centros comerciales / escuelas

- Usar un PC/mini-PC (Intel NUC, Raspberry Pi 4/5, o un PC viejo) como servidor dedicado
- El servidor y los ESP32 deben estar en la **misma red WiFi**
- Para múltiples puntos de clasificación, un solo servidor puede manejar varios ESP32 simultáneamente
- Las imágenes guardadas permiten reentrenar el modelo con datos reales de tu entorno con el tiempo
