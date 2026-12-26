# Documentación técnica de Sign Glove

En este documento se explica qué hace cada parte del código y por qué está hecha así. Los números de línea corresponden a:

- `firmware/ESP32_SIGN_GLOVE_I2C/ESP32_SIGN_GLOVE_I2C.ino` → **firmware**
- `app/sign_glove.py` → **app**

## Índice

1. [Arquitectura](#1-arquitectura)
2. [Firmware del ESP32](#2-firmware-del-esp32)
3. [Protocolo de datos](#3-protocolo-de-datos)
4. [Aplicación en Python](#4-aplicación-en-python)
5. [Cómo se reconoce una seña](#5-cómo-se-reconoce-una-seña)
6. [Archivos que guarda la app](#6-archivos-que-guarda-la-app)
7. [Ajustes](#7-ajustes)
8. [Problemas comunes](#8-problemas-comunes)

---

## 1. Arquitectura

![Arquitectura](img/arquitectura.svg)

El sistema tiene dos programas que se comunican por una sola línea de texto:

- El **firmware** solo mide y envía. No sabe qué es una seña.
- La **app** recibe, calibra, reconoce y responde.

Separarlo así permite cambiar el reconocimiento sin volver a programar el ESP32 y probar la app con la cámara aunque el guante no esté conectado.

---

## 2. Firmware del ESP32

### 2.1 Pines y lectura de los dedos

```cpp
const int pines[] = {32, 33, 34, 35, 36};   // pulgar, índice, medio, anular, meñique   (firmware, línea 10)
```

Los cinco pines pertenecen al **ADC1** del ESP32, que se puede leer sin restricciones aunque el radio esté encendido (el ADC2, en cambio, queda bloqueado cuando se usa Wi-Fi). GPIO34, 35 y 36 son solo de entrada, lo cual no importa porque aquí solo se leen.

En `setup()` (línea 53) se fija la resolución en 12 bits (`analogReadResolution(12)`, valores de 0 a 4095). En `loop()`, cada dedo se lee 16 veces y se promedia (líneas 68–72). El promedio quita el ruido típico del ADC del ESP32 sin necesidad de filtros extra.

### 2.2 MPU6050 por registros I2C

En lugar de usar una librería, el firmware habla con el sensor directamente con dos funciones pequeñas:

- `escribir(reg, valor)` (línea 15) escribe un byte en un registro.
- `leer(reg, buf, n)` (línea 22) pide `n` bytes a partir de un registro. Usa `endTransmission(false)` para no soltar el bus entre la dirección del registro y la lectura (*repeated start*).

`iniciarMPU()` (línea 31) configura el sensor:

| Registro | Valor | Significado |
|---|---|---|
| `0x75` WHO_AM_I | (lectura) | Se imprime en el monitor serie. No se rechaza un valor distinto de `0x68`, porque hay clones compatibles que responden con otro identificador (línea 36). |
| `0x6B` PWR_MGMT_1 | `0x01` | Despierta el sensor y usa el reloj del giroscopio X, más estable que el oscilador interno. |
| `0x6C` PWR_MGMT_2 | `0x00` | Todos los ejes activos. |
| `0x1A` CONFIG | `0x04` | Filtro paso bajo de ~20 Hz para suavizar temblores. |
| `0x19` SMPLRT_DIV | `0x09` | Muestreo a 1 kHz / (1 + 9) = 100 Hz. |
| `0x1B` GYRO_CONFIG | `0x08` | Giroscopio a ±500 °/s → 65.5 unidades por °/s. |
| `0x1C` ACCEL_CONFIG | `0x10` | Acelerómetro a ±8 g → 4096 unidades por g. |

En cada vuelta (líneas 76–84) se leen 14 bytes desde `0x3B`: aceleración X, Y, Z; temperatura (no se usa); giro X, Y, Z. Cada valor ocupa 2 bytes con signo, y `entero()` (línea 49) los une. Luego se dividen entre 4096 y 65.5 para obtener **g** y **°/s**.

### 2.3 Reconexión automática

Si una lectura falla, `mpuOK` pasa a `false`. Al inicio de `loop()` (línea 65), si el sensor no está listo y pasaron 2 s desde el último intento, se vuelve a llamar a `iniciarMPU()`. Así, un cable flojo no obliga a reiniciar el ESP32: cuando el contacto regresa, los datos vuelven solos.

### 2.4 Envío

`snprintf` (líneas 86–89) arma una sola línea JSON. Se envía siempre por USB (`Serial.println`) y por Bluetooth solo si hay un cliente conectado (`SerialBT.hasClient()`, línea 92). El `delay(50)` final, más el tiempo de lectura, da unas 18 lecturas por segundo, suficientes para seguir la mano sin saturar el puerto.

---

## 3. Protocolo de datos

Cada mensaje es una línea de texto terminada en salto de línea, a 115200 baudios:

```json
{"flex":[1830,2104,1995,2230,1702],"mpu_ok":true,"accel":[0.0213,-0.9841,0.1022],"gyro":[1.237,-0.458,3.054]}
```

*(valores de ejemplo)*

| Campo | Tipo | Significado |
|---|---|---|
| `flex` | 5 enteros (0–4095) | Pulgar, índice, medio, anular, meñique. |
| `mpu_ok` | booleano | `false` si el MPU6050 no respondió; entonces `accel` y `gyro` valen 0. |
| `accel` | 3 decimales (g) | Aceleración en X, Y, Z. |
| `gyro` | 3 decimales (°/s) | Velocidad de giro en X, Y, Z. |

Las líneas que no empiezan con `{`, como `WHO_AM_I: 0x68`, la app las ignora.

---

## 4. Aplicación en Python

### 4.1 Clases

| Clase / función | Línea | Responsabilidad |
|---|---|---|
| `cargar_json`, `guardar_json` | 47, 57 | Leer y guardar los archivos de datos. Si un archivo está dañado, se usa un valor por defecto en vez de fallar. |
| `Voz` | 63 | Cola de textos por decir en un hilo aparte, para que la interfaz no se congele mientras habla. |
| `LectorSerial` | 90 | Abre el puerto COM y lee los mensajes en otro hilo. |
| `normalizar_mano` | 134 | Convierte los 21 puntos de MediaPipe en un vector que no depende de dónde esté la mano ni de su tamaño. |
| `comparar` | 141 | Busca la seña grabada más parecida. |
| `Guante` | 158 | Guarda la calibración y convierte un mensaje del ESP32 en un vector de 11 valores. |
| `App` | 189 | Ventana de CustomTkinter, eventos de los botones y ciclo principal. |

### 4.2 Hilos

La interfaz corre en el hilo principal. Hay dos hilos `daemon` que se cierran solos al salir:

- **`LectorSerial._leer`** (línea 109) junta los bytes en un búfer, los corta por saltos de línea e intenta leer cada línea como JSON. Si una línea llega cortada o con basura, se descarta y se sigue con la siguiente. Solo guarda el **último** mensaje válido y su hora, con eso la interfaz siempre ve el dato más nuevo sin acumular retraso.
- **`Voz._trabajar`** (línea 74) toma textos de una `queue.Queue` y los pronuncia uno por uno con `System.Speech` a través de PowerShell. Antes duplica los apóstrofos (`'` → `''`) para que una palabra con apóstrofo no rompa el comando.

### 4.3 Ciclo principal

`_ciclo()` (línea 431) se vuelve a programar con `self.after(30, ...)`, unas 30 veces por segundo:

1. Si la cámara está encendida, toma un cuadro, lo voltea como espejo, busca la mano con MediaPipe y dibuja los puntos (`_procesar_camara`, línea 298).
2. Toma el último dato del guante solo si llegó hace menos de 1 s (`reciente()`, línea 129).
3. Si se está grabando una seña, guarda la muestra. Si no, reconoce según el modo y confirma el resultado.

Usar `after()` en lugar de un `while True` mantiene la ventana respondiendo, porque Tkinter necesita su propio ciclo de eventos.

---

## 5. Cómo se reconoce una seña

### 5.1 Vector de la cámara

MediaPipe da 21 puntos (x, y, z) de la mano. `normalizar_mano` (línea 134):

1. Resta la muñeca (punto 0) a todos los puntos: así no importa en qué parte de la imagen esté la mano.
2. Divide entre la distancia más grande a la muñeca: así no importa si la mano está cerca o lejos.
3. Aplana el resultado en un vector de **63 valores**.

### 5.2 Vector del guante

`Guante.vector` (línea 178) produce **11 valores**:

- **5 flexiones** escaladas entre la calibración: `(lectura − abierta) / (cerrada − abierta)`, recortadas entre 0 y 1. 0 es dedo estirado y 1 es dedo doblado, sin importar el sensor ni la mano. Si el divisor de voltaje quedó al revés, la fórmula también lo corrige, porque solo depende de los dos extremos medidos.
- **3 aceleraciones** divididas entre 2: la orientación de la mano (la gravedad marca hacia dónde apunta).
- **3 giros** divididos entre 250: qué tan rápido se mueve.

Las divisiones dejan los 11 valores en rangos parecidos (aprox. de −1 a 1), para que ninguno pese mucho más que los otros al medir distancias.

### 5.3 Comparación (vecino más cercano)

`comparar` (línea 141) mide la distancia del vector actual contra **cada muestra grabada** y se queda con la más cercana:

| Fuente | Distancia | Umbral |
|---|---|---|
| Cámara | promedio de diferencias absolutas | `UMBRAL_CAMARA = 0.22` |
| Guante | raíz del promedio de diferencias al cuadrado | `UMBRAL_GUANTE = 0.20` |

Si la mejor distancia supera el umbral, el resultado es «ninguna seña». Esto evita que cualquier movimiento se traduzca como la palabra más parecida.

Se eligió este método en vez de entrenar un modelo porque permite **aprender una seña nueva en segundos** con 20 muestras, sin reentrenar nada, y es fácil de explicar y depurar.

### 5.4 Modos

- **Cámara:** solo el resultado de la cámara.
- **Guante:** solo el del guante.
- **Híbrido:** las dos fuentes deben dar la **misma** seña (línea 454). Es más estricto: tiene menos falsos positivos, a cambio de reconocer un poco menos.

### 5.5 Confirmación

`_confirmar` (línea 404) evita que una seña de paso se escriba:

- Un resultado se acepta cuando aparece **6 cuadros seguidos** (`CONFIRMACIONES`).
- No se repite la misma seña hasta que la mano vuelve a reposo (6 cuadros sin seña). Así, mantener «HOLA» no escribe «HOLA HOLA HOLA».
- Una **palabra** se agrega a la frase y se dice de inmediato. Una **letra** se acumula, y `_revisar_deletreo` (línea 424) dice la palabra deletreada cuando pasan 2 s sin letras nuevas.

### 5.6 I y J

En el alfabeto manual, la J es la forma de la I con un movimiento del meñique. `_distinguir_i_j` (línea 393) cambia una I por J si:

- la punta del meñique (punto 20) se movió más de 0.08 en los últimos 15 cuadros de la cámara, **o**
- el giroscopio marca más de 120 °/s (`GIRO_J`).

### 5.7 Calibración y aprendizaje

- **Calibrar** (`_calibrar`, línea 317): durante 1.5 s se promedian las lecturas de los dedos. Se hace para la mano abierta y para la cerrada. Es válida si cada dedo cambia al menos `DIFERENCIA_MINIMA = 10`; si no, probablemente un sensor está mal conectado.
- **Agregar seña** (`_agregar`, línea 333, y `_grabar_muestra`, línea 341): se graban `MUESTRAS_POR_SENA = 20` vectores. En modo Híbrido se cuentan las muestras de las dos fuentes juntas, así que quedan unas 10 de cada una.

---

## 6. Archivos que guarda la app

Se crean en la carpeta desde donde se ejecuta la app:

```jsonc
// senas_aprendidas.json — cámara: palabra → lista de vectores de 63 valores
{ "HOLA": [[0.0, 0.0, 0.0, 0.12, -0.08, ...], ...] }

// senas_guante_mpu.json — calibración y señas del guante (vectores de 11 valores)
{ "calibracion": { "abierta": [1210, 1340, ...], "cerrada": [2650, 2810, ...] },
  "senas": { "A": [[0.93, 0.88, 0.91, 0.95, 0.90, 0.02, -0.49, 0.05, 0.0, 0.01, 0.0], ...] } }

// frases_guardadas.json
["Necesito retirar este medicamento", "Gracias"]
```

*(valores de ejemplo)*

---

## 7. Ajustes

Todos están al inicio de `app/sign_glove.py` (líneas 36–44):

| Constante | Valor | Para qué cambiarla |
|---|---|---|
| `UMBRAL_CAMARA` | 0.22 | Más bajo = más estricto con la cámara. |
| `UMBRAL_GUANTE` | 0.20 | Más bajo = más estricto con el guante. |
| `DIFERENCIA_MINIMA` | 10 | Diferencia mínima abierta/cerrada por dedo. |
| `MUESTRAS_POR_SENA` | 20 | Más muestras = reconocimiento más estable. |
| `CONFIRMACIONES` | 6 | Más alto = más lento, pero con menos errores. |
| `ESPERA_DELETREO` | 2.0 s | Pausa para cerrar una palabra deletreada. |
| `DATOS_VIEJOS` | 1.0 s | Tiempo sin datos para considerar desconectado el guante. |
| `GIRO_J` | 120 °/s | Giro que separa la J de la I. |

---

## 8. Problemas comunes

| Síntoma | Causa probable y solución |
|---|---|
| `AttributeError: module 'mediapipe' has no attribute 'solutions'` | Tienes una versión de MediaPipe sin la API clásica. Usa Python 3.12 e instala `requirements.txt` (MediaPipe 0.10.21). |
| «No se pudo abrir el puerto» | El monitor serie de Arduino IDE u otro programa tiene el puerto abierto: ciérralo. |
| Con Bluetooth no llegan datos | Estás usando el puerto COM **entrante**. Usa el **saliente** (Más opciones de Bluetooth → Puertos COM). |
| `MPU6050: sin datos` | Revisa SDA (GPIO21), SCL (GPIO22) y que el módulo esté a 3.3 V. El ESP32 reintenta solo cada 2 s. |
| «La diferencia es menor a 10» al calibrar | Un dedo casi no cambia: revisa ese sensor y su resistencia del divisor. |
| No se escucha la voz | `System.Speech` requiere Windows. Revisa también el volumen y la salida de audio. |
