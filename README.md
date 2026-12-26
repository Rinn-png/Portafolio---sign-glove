# 🧤 Sign Glove — guante traductor de señas

![ESP32](https://img.shields.io/badge/ESP32-Arduino-00979D?logo=arduino&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![MediaPipe](https://img.shields.io/badge/MediaPipe-Hands-0097A7)
![OpenCV](https://img.shields.io/badge/OpenCV-4.11-5C3EE8?logo=opencv&logoColor=white)
![Bluetooth](https://img.shields.io/badge/Bluetooth-SPP-0082FC?logo=bluetooth&logoColor=white)

Guante con **5 sensores flex** y un **MPU6050** conectado a un **ESP32**. El ESP32 manda sus lecturas por USB o por Bluetooth a una **aplicación de escritorio en Python**. La aplicación reconoce las señas con el guante, con la cámara web o con los dos a la vez, las muestra como texto y **las dice en voz alta**.

> Proyecto Integrador de la materia **Sistemas Programables**, Ingeniería en Sistemas Computacionales, TESCI (2026).

---

## ¿Por qué?

En una farmacia, una ventanilla o una recepción, una persona sorda puede encontrarse sin un intérprete disponible y la conversación se vuelve lenta y confusa. Sign Glove propone un puente: **gesto → traducción → respuesta**, en texto o en voz.

El principio de diseño es **conectar, no reemplazar**. Es una herramienta de accesibilidad que complementa a la comunidad sorda y a los intérpretes, sin pretender sustituirlos.

## ¿Cómo funciona?

![Arquitectura de Sign Glove](docs/img/arquitectura.svg)

1. **Guante.** Cada sensor flex cambia su resistencia al doblar el dedo. El MPU6050 mide la aceleración y el giro de la mano.
2. **ESP32.** Lee los 5 dedos con su ADC de 12 bits (promedio de 16 lecturas) y el MPU6050 directamente por sus registros I2C. Con eso arma un mensaje JSON unas 18 veces por segundo y lo envía por USB y por Bluetooth clásico.
3. **App en Python.** Recibe los mensajes en un hilo aparte, compara la seña con las que el usuario ya grabó (vecino más cercano) y, cuando la misma seña se mantiene varios cuadros seguidos, la confirma, la escribe y la pronuncia.

La explicación detallada, con referencias a las líneas del código, está en [`docs/DOCUMENTACION.md`](docs/DOCUMENTACION.md).

## Funciones

| Función | Qué hace |
|---|---|
| **3 modos de reconocimiento** | **Cámara** (MediaPipe Hands, 21 puntos de la mano), **Guante** (5 flex + acelerómetro + giroscopio) e **Híbrido** (solo acepta la seña si las dos fuentes coinciden). |
| **Calibración por usuario** | Se registran la mano abierta y la mano cerrada. Cada dedo se escala de 0 a 1 entre esos dos extremos, así funciona con manos y sensores distintos. |
| **Aprender señas nuevas** | Escribes la palabra o letra y mantienes la seña. Se graban 20 muestras y se guardan en JSON. |
| **Palabras y deletreo** | Una palabra completa se dice en cuanto se confirma. Las letras se van juntando y la palabra deletreada se dice tras 2 s sin letras nuevas. |
| **I y J** | La J es una I con movimiento: si el meñique se desplaza en la cámara o el giroscopio detecta un giro rápido, la I se toma como J. |
| **Frases** | La frase que se va armando se puede decir completa, guardar o borrar. |
| **Gestión de señas** | Ventana con las palabras aprendidas y opción para eliminarlas. |
| **Conexión robusta** | USB o Bluetooth SPP (`SIGN_GLOVE`). Si el MPU6050 se desconecta, el ESP32 lo vuelve a iniciar cada 2 s. |

## Hardware

| Componente | Cantidad | Uso |
|---|---|---|
| ESP32 DevKit (ESP-WROOM-32, modelo clásico con Bluetooth clásico) | 1 | Lectura de sensores y envío de datos |
| Sensor flex | 5 | Flexión de cada dedo |
| Resistencia fija (divisor de voltaje) | 5 | Una por sensor flex |
| Módulo MPU6050 | 1 | Aceleración y giro de la mano |
| Guante, cables y cable USB | — | Montaje |

### Conexiones

![Diagrama de conexiones](docs/img/conexiones.svg)

| Señal | Pin del ESP32 |
|---|---|
| Flex pulgar | GPIO32 |
| Flex índice | GPIO33 |
| Flex medio | GPIO34 |
| Flex anular | GPIO35 |
| Flex meñique | GPIO36 (VP) |
| MPU6050 SDA | GPIO21 |
| MPU6050 SCL | GPIO22 |
| MPU6050 VCC / GND | 3V3 / GND |

## Instalación

### 1. Firmware del ESP32

1. Instala [Arduino IDE 2](https://www.arduino.cc/en/software).
2. En **Herramientas → Placa → Gestor de placas**, instala **esp32 de Espressif Systems**.
3. Abre `firmware/ESP32_SIGN_GLOVE_I2C/ESP32_SIGN_GLOVE_I2C.ino`.
4. Elige la placa **ESP32 Dev Module** y el puerto COM del ESP32, y súbelo.

No hace falta instalar librerías: `Wire` y `BluetoothSerial` vienen con el paquete de placas. `BluetoothSerial` solo funciona con el ESP32 clásico; las variantes S2, S3 y C3 no tienen Bluetooth clásico.

### 2. Aplicación en Python (Windows)

Usa **Python 3.12** (sirve de 3.9 a 3.12). La app usa `mp.solutions.hands` de MediaPipe. Esa API ya no viene en las versiones recientes de MediaPipe (de la 0.10.30 en adelante), por eso `requirements.txt` fija la **0.10.21**, que no tiene versión para Python 3.13.

```powershell
git clone https://github.com/Rinn-png/Portafolio---sign-glove.git
cd Portafolio---sign-glove
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r app\requirements.txt
python app\sign_glove.py
```

### 3. Conexión por Bluetooth (opcional)

En Windows: **Configuración → Bluetooth y dispositivos → Agregar dispositivo → Bluetooth**, y elige `SIGN_GLOVE`. Windows crea dos puertos COM para el guante: en la app usa el **saliente**. Lo encuentras en **Más opciones de Bluetooth → Puertos COM**.

## Uso

1. **Conectar.** Elige el puerto COM (USB o Bluetooth) y pulsa **Conectar**. La línea `Flex: [...] | MPU6050: datos válidos` confirma que llegan datos.
2. **Calibrar.** Con la mano abierta pulsa **Mano abierta** y mantén la posición 1.5 s. Repite con **Mano cerrada**. La calibración es válida si cada dedo cambia al menos 10 unidades.
3. **Elegir modo.** Cámara, Guante o Híbrido. Para Cámara e Híbrido pulsa **Iniciar / detener cámara**.
4. **Enseñar una seña.** Escribe la palabra o letra, pulsa **+ Agregar seña** y mantén la seña hasta que aparezca «Seña guardada».
5. **Traducir.** Haz la seña y mantenla un momento: aparece en grande, se agrega a la frase y se pronuncia.
6. **Frases.** Usa **Hablar frase**, **Guardar frase** o **Borrar**.

La app crea tres archivos en la carpeta desde donde la ejecutas: `senas_aprendidas.json` (cámara), `senas_guante_mpu.json` (calibración y señas del guante) y `frases_guardadas.json`. Son datos de cada usuario, por eso `.gitignore` los deja fuera del repositorio.

## Estructura

```
sign-glove/
├── firmware/
│   └── ESP32_SIGN_GLOVE_I2C/
│       └── ESP32_SIGN_GLOVE_I2C.ino   # lectura de sensores y envío JSON (USB + Bluetooth)
├── app/
│   ├── sign_glove.py                  # interfaz, reconocimiento y voz
│   └── requirements.txt               # versiones probadas de las dependencias
├── docs/
│   ├── DOCUMENTACION.md               # explicación del código línea por línea
│   ├── presentacion-sign-glove.pptx   # presentación del proyecto
│   └── img/                           # diagramas de arquitectura y conexiones
├── .gitignore
└── README.md
```

## Tecnologías

- **Firmware:** C++ (Arduino) sobre ESP32, ADC de 12 bits, bus I2C con acceso directo a registros y Bluetooth clásico (SPP).
- **App:** Python, CustomTkinter (interfaz), pySerial (puerto COM), OpenCV (cámara), MediaPipe Hands (puntos de la mano), NumPy (vectores y distancias) y Pillow.
- **Voz:** `System.Speech` de Windows, llamado desde PowerShell en un hilo aparte.

## Limitaciones

- Reconoce **las señas que el usuario graba**; no es un diccionario completo de LSM.
- La voz depende de Windows; en otro sistema el texto solo se imprime en la consola.
- El modo Guante necesita que el MPU6050 responda (`mpu_ok: true`).
- La cámara que se usa es la predeterminada (índice 0).

## Hoja de ruta

1. **Prototipo funcional:** conexión y reconocimiento básico.
2. **Pruebas y ergonomía:** comodidad del guante y precisión.
3. **Piloto con usuarios:** pruebas en situaciones reales.
4. **Escalamiento de vocabulario:** más señas y frases.

## Equipo

- Edgar Gabriel Barron Plata
- Alejandro Dominguez Paredes
- María Paola Pellón Aguilar
- Ricardo Enrique Rincón Aldama

---

Documentación y diagramas del repositorio preparados con apoyo de Claude (Anthropic).
