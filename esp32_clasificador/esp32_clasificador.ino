/*
  Clasificador de Residuos — ESP32-S3 CAM
  =========================================
  Flujo:
    1. Sensor PIR detecta movimiento
    2. Enciende cinta de LEDs (GPIO controlado por transistor/MOSFET)
    3. Espera 400 ms a que el objeto se estabilice y los LEDs enciendan
    4. Toma foto con la cámara OV2640
    5. Envía la foto al servidor FastAPI por HTTP POST
    6. Recibe JSON con tipo de residuo y confianza
    7. Muestra resultado en display TFT
    8. Si confianza baja, reintenta hasta MAX_REINTENTOS veces

  Librerías necesarias (instalar desde el Arduino Library Manager):
    - ESP32 board package (Espressif Systems)
    - TFT_eSPI  (Bodmer)          — display TFT
    - ArduinoJson (Benoit Blanchon) — parsear respuesta JSON

  Pines por defecto (ajustar según tu módulo):
    - Sensor PIR  → GPIO 13
    - Control LEDs → GPIO 12  (via transistor NPN o MOSFET)
    - Display TFT → configurado en User_Setup.h de TFT_eSPI

  IMPORTANTE: En User_Setup.h de TFT_eSPI debes definir los pines SPI
  según tu display (ST7735, ILI9341, etc.)
*/

#include "esp_camera.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <TFT_eSPI.h>

// ---------------------------------------------------------------------------
// Configuración — EDITAR ANTES DE USAR
// ---------------------------------------------------------------------------

const char* WIFI_SSID     = "TU_RED_WIFI";
const char* WIFI_PASSWORD = "TU_CONTRASEÑA";
const char* SERVER_URL    = "http://192.168.1.100:8000/classify";
//                                 ^^^^^^^^^^^^^^^^^
//                                 IP de la PC con el servidor FastAPI
//                                 Usar /classify_multi para múltiples capturas

// Pines
#define PIN_PIR     13    // Sensor de movimiento
#define PIN_LEDS    12    // Control cinta LEDs (HIGH = encendido)

// Tiempos
#define DELAY_LEDS_MS      400   // Espera tras encender LEDs antes de capturar
#define DELAY_COOLDOWN_MS 3000   // Espera tras clasificar antes de aceptar nuevo objeto
#define MAX_REINTENTOS       3   // Intentos si confianza baja

// Umbral de confianza (debe coincidir con el del servidor)
#define CONFIDENCE_THRESHOLD  0.65

// ---------------------------------------------------------------------------
// Configuración de cámara para ESP32-S3 (OV2640)
// Ajustar PWDN_GPIO_NUM, RESET_GPIO_NUM según tu placa exacta
// ---------------------------------------------------------------------------

#define PWDN_GPIO_NUM    -1
#define RESET_GPIO_NUM   -1
#define XCLK_GPIO_NUM    15
#define SIOD_GPIO_NUM     4
#define SIOC_GPIO_NUM     5
#define Y9_GPIO_NUM      16
#define Y8_GPIO_NUM      17
#define Y7_GPIO_NUM      18
#define Y6_GPIO_NUM      12   // OJO: cambiar PIN_LEDS si hay conflicto
#define Y5_GPIO_NUM      10
#define Y4_GPIO_NUM       8
#define Y3_GPIO_NUM       9
#define Y2_GPIO_NUM      11
#define VSYNC_GPIO_NUM    6
#define HREF_GPIO_NUM     7
#define PCLK_GPIO_NUM    13   // OJO: cambiar PIN_PIR si hay conflicto

// ---------------------------------------------------------------------------
// Globals
// ---------------------------------------------------------------------------

TFT_eSPI tft = TFT_eSPI();

struct Resultado {
  String label_es;
  String label_en;
  float  confidence;
  int    r, g, b;
  bool   ok;
};

// ---------------------------------------------------------------------------
// Inicialización de cámara
// ---------------------------------------------------------------------------

bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer   = LEDC_TIMER_0;
  config.pin_d0       = Y2_GPIO_NUM;
  config.pin_d1       = Y3_GPIO_NUM;
  config.pin_d2       = Y4_GPIO_NUM;
  config.pin_d3       = Y5_GPIO_NUM;
  config.pin_d4       = Y6_GPIO_NUM;
  config.pin_d5       = Y7_GPIO_NUM;
  config.pin_d6       = Y8_GPIO_NUM;
  config.pin_d7       = Y9_GPIO_NUM;
  config.pin_xclk     = XCLK_GPIO_NUM;
  config.pin_pclk     = PCLK_GPIO_NUM;
  config.pin_vsync    = VSYNC_GPIO_NUM;
  config.pin_href     = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn     = PWDN_GPIO_NUM;
  config.pin_reset    = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;

  // Calidad alta para mejor clasificación
  config.frame_size    = FRAMESIZE_VGA;   // 640x480 — buen balance velocidad/calidad
  config.jpeg_quality  = 10;              // 0-63, menor = mejor calidad
  config.fb_count      = 1;

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Error iniciando cámara: 0x%x\n", err);
    return false;
  }

  // Ajustes de imagen para fondo negro con LEDs
  sensor_t* s = esp_camera_sensor_get();
  s->set_brightness(s, 1);       // Subir brillo ligeramente
  s->set_contrast(s, 1);         // Más contraste
  s->set_saturation(s, 0);
  s->set_whitebal(s, 1);         // Balance de blancos auto
  s->set_awb_gain(s, 1);
  s->set_exposure_ctrl(s, 1);    // Exposición automática
  s->set_aec2(s, 1);
  s->set_ae_level(s, 0);

  return true;
}

// ---------------------------------------------------------------------------
// Display
// ---------------------------------------------------------------------------

void mostrarEsperando() {
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(TFT_DARKGREY, TFT_BLACK);
  tft.setTextSize(2);
  tft.setCursor(10, 60);
  tft.println("Esperando");
  tft.println("residuo...");
}

void mostrarProcesando() {
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(TFT_CYAN, TFT_BLACK);
  tft.setTextSize(2);
  tft.setCursor(10, 70);
  tft.println("Analizando...");
}

void mostrarResultado(const Resultado& r) {
  tft.fillScreen(TFT_BLACK);

  // Color de fondo según tipo de residuo (tenue)
  uint16_t color = tft.color565(r.r, r.g, r.b);

  // Barra de color en la parte superior
  tft.fillRect(0, 0, tft.width(), 40, color);

  // Tipo de residuo — texto grande
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.setTextSize(3);
  tft.setCursor(10, 50);
  tft.println(r.label_es);

  // Confianza
  tft.setTextSize(2);
  tft.setTextColor(TFT_YELLOW, TFT_BLACK);
  tft.setCursor(10, 100);
  tft.print("Conf: ");
  tft.print((int)(r.confidence * 100));
  tft.println("%");

  // Barra de confianza visual
  int barWidth = (int)(r.confidence * (tft.width() - 20));
  tft.drawRect(10, 125, tft.width() - 20, 14, TFT_WHITE);
  tft.fillRect(11, 126, barWidth - 2, 12, color);
}

void mostrarError(const String& msg) {
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(TFT_RED, TFT_BLACK);
  tft.setTextSize(2);
  tft.setCursor(10, 60);
  tft.println("Error:");
  tft.setTextSize(1);
  tft.println(msg);
}

void mostrarBajaConfianza(const Resultado& r) {
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(TFT_ORANGE, TFT_BLACK);
  tft.setTextSize(2);
  tft.setCursor(10, 40);
  tft.println("Confianza baja");
  tft.setTextSize(1);
  tft.setCursor(10, 80);
  tft.println("Mejor estimado:");
  tft.setTextSize(2);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.setCursor(10, 100);
  tft.println(r.label_es);
  tft.setTextSize(1);
  tft.setTextColor(TFT_YELLOW, TFT_BLACK);
  tft.setCursor(10, 130);
  tft.print((int)(r.confidence * 100));
  tft.println("% confianza");
}

// ---------------------------------------------------------------------------
// Envío al servidor
// ---------------------------------------------------------------------------

Resultado enviarAlServidor(camera_fb_t* fb) {
  Resultado res;
  res.ok = false;

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi desconectado");
    return res;
  }

  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "image/jpeg");
  http.setTimeout(10000);  // 10 segundos timeout

  Serial.printf("Enviando imagen %d bytes...\n", fb->len);
  int httpCode = http.POST(fb->buf, fb->len);

  if (httpCode != 200) {
    Serial.printf("HTTP error: %d\n", httpCode);
    http.end();
    return res;
  }

  String payload = http.getString();
  http.end();
  Serial.println("Respuesta: " + payload);

  // Parsear JSON
  StaticJsonDocument<512> doc;
  DeserializationError err = deserializeJson(doc, payload);
  if (err) {
    Serial.println("Error parseando JSON: " + String(err.c_str()));
    return res;
  }

  res.label_es   = doc["label_es"].as<String>();
  res.label_en   = doc["label_en"].as<String>();
  res.confidence = doc["confidence"].as<float>();
  res.ok         = true;

  // Color RGB desde el servidor
  if (doc.containsKey("color_rgb")) {
    res.r = doc["color_rgb"][0];
    res.g = doc["color_rgb"][1];
    res.b = doc["color_rgb"][2];
  } else {
    res.r = res.g = res.b = 128;
  }

  // Verificar si el servidor indicó baja confianza
  String status = doc["status"].as<String>();
  if (status == "low_confidence") {
    res.ok = false;  // Señal para reintentar
  }

  return res;
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

void setup() {
  Serial.begin(115200);
  delay(500);

  // Pines
  pinMode(PIN_PIR,  INPUT);
  pinMode(PIN_LEDS, OUTPUT);
  digitalWrite(PIN_LEDS, LOW);

  // Display
  tft.init();
  tft.setRotation(1);
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.setTextSize(2);
  tft.setCursor(10, 60);
  tft.println("Iniciando...");

  // Cámara
  if (!initCamera()) {
    mostrarError("Fallo camara");
    while (true) delay(1000);
  }

  // WiFi
  tft.setCursor(10, 90);
  tft.println("Conectando WiFi...");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  int intentos = 0;
  while (WiFi.status() != WL_CONNECTED && intentos < 20) {
    delay(500);
    Serial.print(".");
    intentos++;
  }

  if (WiFi.status() != WL_CONNECTED) {
    mostrarError("Sin WiFi");
    while (true) delay(1000);
  }

  Serial.println("\nWiFi conectado: " + WiFi.localIP().toString());
  mostrarEsperando();
}

// ---------------------------------------------------------------------------
// Loop principal
// ---------------------------------------------------------------------------

void loop() {
  // Esperar detección del sensor PIR
  if (digitalRead(PIN_PIR) == LOW) {
    delay(50);
    return;
  }

  Serial.println("Movimiento detectado");

  // Encender LEDs
  digitalWrite(PIN_LEDS, HIGH);
  delay(DELAY_LEDS_MS);  // Esperar a que los LEDs estabilicen y el objeto se pose

  mostrarProcesando();

  Resultado mejorResultado;
  mejorResultado.ok         = false;
  mejorResultado.confidence = 0;

  // Intentos de clasificación
  for (int intento = 0; intento < MAX_REINTENTOS; intento++) {

    if (intento > 0) {
      Serial.printf("Reintento %d/%d\n", intento + 1, MAX_REINTENTOS);
      delay(300);  // Pequeña pausa entre capturas
    }

    // Tomar foto
    camera_fb_t* fb = esp_camera_fb_get();
    if (!fb) {
      Serial.println("Error capturando imagen");
      continue;
    }

    Resultado res = enviarAlServidor(fb);
    esp_camera_fb_return(fb);

    if (!res.ok && res.confidence == 0) {
      // Error de comunicación — no hay resultado válido
      continue;
    }

    // Guardar el mejor resultado hasta ahora
    if (res.confidence > mejorResultado.confidence) {
      mejorResultado = res;
      mejorResultado.ok = true;
    }

    // Si la confianza es suficiente, no necesitamos más intentos
    if (res.confidence >= CONFIDENCE_THRESHOLD) {
      Serial.printf("Confianza OK en intento %d\n", intento + 1);
      break;
    }
  }

  // Apagar LEDs
  digitalWrite(PIN_LEDS, LOW);

  // Mostrar resultado
  if (!mejorResultado.ok) {
    mostrarError("Sin respuesta del servidor");
  } else if (mejorResultado.confidence < CONFIDENCE_THRESHOLD) {
    mostrarBajaConfianza(mejorResultado);
    Serial.printf("Baja confianza final: %s (%.1f%%)\n",
                  mejorResultado.label_es.c_str(),
                  mejorResultado.confidence * 100);
  } else {
    mostrarResultado(mejorResultado);
    Serial.printf("Resultado: %s (%.1f%%)\n",
                  mejorResultado.label_es.c_str(),
                  mejorResultado.confidence * 100);
  }

  // Cooldown — evitar múltiples detecciones del mismo objeto
  delay(DELAY_COOLDOWN_MS);
  mostrarEsperando();
}
