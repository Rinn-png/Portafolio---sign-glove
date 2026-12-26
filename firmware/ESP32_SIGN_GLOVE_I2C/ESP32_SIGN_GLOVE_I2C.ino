// SIGN GLOVE - Firmware ESP32
// Lee 5 sensores flex y el MPU6050 (lectura directa de registros por I2C)
// y publica un mensaje JSON por USB y por Bluetooth clásico (SPP "SIGN_GLOVE").

#include <Wire.h>
#include <BluetoothSerial.h>

BluetoothSerial SerialBT;

const int pines[] = {32, 33, 34, 35, 36};   // pulgar, índice, medio, anular, meñique
const uint8_t MPU = 0x68;                   // dirección I2C del MPU6050
bool mpuOK = false;
unsigned long ultimoIntento = 0;

bool escribir(uint8_t reg, uint8_t valor) {
  Wire.beginTransmission(MPU);
  Wire.write(reg);
  Wire.write(valor);
  return Wire.endTransmission() == 0;
}

bool leer(uint8_t reg, uint8_t *buf, uint8_t n) {
  Wire.beginTransmission(MPU);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(MPU, n) != n) return false;
  for (int i = 0; i < n; i++) buf[i] = Wire.read();
  return true;
}

void iniciarMPU() {
  mpuOK = false;
  uint8_t id = 0;
  if (leer(0x75, &id, 1)) {
    Serial.printf("WHO_AM_I: 0x%02X\n", id);
    // No se rechazan automáticamente las variantes compatibles por su identificador.
    if (escribir(0x6B, 0x01)) {              // despertar, reloj del giroscopio X
      delay(100);
      mpuOK = escribir(0x6C, 0x00) &&        // todos los ejes activos
              escribir(0x1A, 0x04) &&        // filtro paso bajo
              escribir(0x19, 0x09) &&        // divisor de muestreo
              escribir(0x1B, 0x08) &&        // giroscopio ±500 °/s
              escribir(0x1C, 0x10);          // acelerómetro ±8 g
    }
  }
  ultimoIntento = millis();
}

int16_t entero(const uint8_t *b) {
  return (int16_t)((uint16_t(b[0]) << 8) | b[1]);
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);                 // 0 - 4095
  for (int pin : pines) pinMode(pin, INPUT);
  Wire.begin(21, 22);                       // SDA, SCL
  Wire.setClock(100000);
  delay(500);
  iniciarMPU();
  SerialBT.begin("SIGN_GLOVE");
}

void loop() {
  if (!mpuOK && millis() - ultimoIntento >= 2000) iniciarMPU();   // reintento cada 2 s

  int f[5];
  for (int i = 0; i < 5; i++) {             // promedio de 16 lecturas por dedo
    long suma = 0;
    for (int j = 0; j < 16; j++) suma += analogRead(pines[i]);
    f[i] = suma / 16;
  }

  float ax = 0, ay = 0, az = 0, gx = 0, gy = 0, gz = 0;
  uint8_t b[14];
  if (mpuOK) {
    mpuOK = leer(0x3B, b, 14);
    if (mpuOK) {
      ax = entero(b) / 4096.0f;      ay = entero(b + 2) / 4096.0f;  az = entero(b + 4) / 4096.0f;
      gx = entero(b + 8) / 65.5f;    gy = entero(b + 10) / 65.5f;   gz = entero(b + 12) / 65.5f;
    } else {
      ultimoIntento = millis();
    }
  }

  char datos[320];
  snprintf(datos, sizeof(datos),
           "{\"flex\":[%d,%d,%d,%d,%d],\"mpu_ok\":%s,\"accel\":[%.4f,%.4f,%.4f],\"gyro\":[%.3f,%.3f,%.3f]}",
           f[0], f[1], f[2], f[3], f[4], mpuOK ? "true" : "false", ax, ay, az, gx, gy, gz);

  Serial.println(datos);
  if (SerialBT.hasClient()) SerialBT.println(datos);
  delay(50);
}
