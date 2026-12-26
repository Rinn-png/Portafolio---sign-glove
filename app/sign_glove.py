"""
SIGN GLOVE - Interfaz hombre-máquina en Python
Guante inteligente de traducción de señas (Proyecto Integrador, Sistemas Programables)

Recibe por puerto COM (USB o Bluetooth SPP "SIGN_GLOVE") los mensajes JSON del ESP32:
    {"flex":[f1,f2,f3,f4,f5],"mpu_ok":true,"accel":[ax,ay,az],"gyro":[gx,gy,gz]}
Reconoce señas con tres modos: cámara (MediaPipe Hands), guante (sensores flex + MPU6050)
e híbrido (las dos fuentes deben coincidir). Muestra el texto y lo dice en voz alta.

Dependencias:  pip install customtkinter pyserial opencv-python mediapipe numpy pillow
Voz: System.Speech de Windows (a través de PowerShell).
"""

import json
import os
import queue
import subprocess
import threading
import time

import customtkinter as ctk
import cv2
import mediapipe as mp
import numpy as np
import serial
import serial.tools.list_ports
from PIL import Image
from tkinter import messagebox

# ---------------- ARCHIVOS ----------------
ARCHIVO_CAMARA = "senas_aprendidas.json"     # muestras de la cámara (21 puntos por muestra)
ARCHIVO_GUANTE = "senas_guante_mpu.json"     # calibración y muestras del guante
ARCHIVO_FRASES = "frases_guardadas.json"     # frases construidas por el usuario

# ---------------- AJUSTES ----------------
BAUDIOS = 115200
UMBRAL_CAMARA = 0.22        # distancia promedio máxima entre puntos normalizados
UMBRAL_GUANTE = 0.20        # distancia cuadrática media máxima del vector del guante
DIFERENCIA_MINIMA = 10      # diferencia mínima abierta/cerrada por dedo para aceptar la calibración
MUESTRAS_POR_SENA = 20      # muestras que se graban al agregar una seña
CONFIRMACIONES = 6          # cuadros seguidos con la misma seña para confirmarla
ESPERA_DELETREO = 2.0       # segundos sin letras nuevas para pronunciar la palabra deletreada
DATOS_VIEJOS = 1.0          # segundos sin datos del guante para considerarlos no recientes
GIRO_J = 120.0              # °/s; movimiento que distingue J de I


def cargar_json(ruta, defecto):
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return defecto


def guardar_json(ruta, datos):
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


# ---------------- VOZ ----------------
class Voz:
    """Cola de síntesis de voz: cada texto se pronuncia en orden, sin bloquear la interfaz."""

    def __init__(self):
        self.cola = queue.Queue()
        threading.Thread(target=self._trabajar, daemon=True).start()

    def decir(self, texto):
        if texto:
            self.cola.put(texto)

    def _trabajar(self):
        while True:
            texto = self.cola.get().replace("'", "''")
            comando = (
                "Add-Type -AssemblyName System.Speech; "
                "$v = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$v.Speak('{texto}')"
            )
            try:
                subprocess.run(["powershell", "-NoProfile", "-Command", comando],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except FileNotFoundError:
                print("Voz no disponible (se requiere Windows):", texto)


# ---------------- COMUNICACIÓN CON EL ESP32 ----------------
class LectorSerial:
    """Lee mensajes JSON terminados en salto de línea desde el puerto COM, en un hilo aparte."""

    def __init__(self):
        self.puerto = None
        self.activo = False
        self.ultimo = None
        self.hora_ultimo = 0.0

    def conectar(self, nombre):
        self.puerto = serial.Serial(nombre, BAUDIOS, timeout=1)
        self.activo = True
        threading.Thread(target=self._leer, daemon=True).start()

    def desconectar(self):
        self.activo = False
        if self.puerto and self.puerto.is_open:
            self.puerto.close()

    def _leer(self):
        bufer = ""
        while self.activo:
            try:
                bufer += self.puerto.read(self.puerto.in_waiting or 1).decode("utf-8", "ignore")
            except (serial.SerialException, OSError):
                self.activo = False
                break
            while "\n" in bufer:
                linea, bufer = bufer.split("\n", 1)
                linea = linea.strip()
                if linea.startswith("{"):
                    try:
                        datos = json.loads(linea)
                    except json.JSONDecodeError:
                        continue
                    if "flex" in datos and len(datos["flex"]) == 5:
                        self.ultimo = datos
                        self.hora_ultimo = time.time()

    def reciente(self):
        return self.ultimo is not None and time.time() - self.hora_ultimo < DATOS_VIEJOS


# ---------------- RECONOCIMIENTO ----------------
def normalizar_mano(puntos):
    """Resta la muñeca y divide entre la mayor distancia para no depender de posición ni escala."""
    p = np.array(puntos, dtype=float) - np.array(puntos[0], dtype=float)
    escala = np.max(np.linalg.norm(p, axis=1))
    return (p / escala).flatten() if escala > 0 else None


def comparar(vector, patrones, umbral, metrica):
    """Devuelve la palabra más parecida y su distancia, o (None, distancia) si supera el umbral."""
    mejor, mejor_dist = None, float("inf")
    for palabra, muestras in patrones.items():
        for m in muestras:
            m = np.array(m, dtype=float)
            if m.shape != vector.shape:
                continue
            if metrica == "promedio":
                d = np.mean(np.abs(vector - m))
            else:
                d = np.sqrt(np.mean((vector - m) ** 2))
            if d < mejor_dist:
                mejor, mejor_dist = palabra, d
    return (mejor, mejor_dist) if mejor_dist <= umbral else (None, mejor_dist)


class Guante:
    """Calibración y vector de características del guante (5 flexiones + 3 aceleraciones + 3 giros)."""

    def __init__(self):
        datos = cargar_json(ARCHIVO_GUANTE, {"calibracion": {}, "senas": {}})
        self.abierta = datos["calibracion"].get("abierta")
        self.cerrada = datos["calibracion"].get("cerrada")
        self.senas = datos.get("senas", {})

    def guardar(self):
        guardar_json(ARCHIVO_GUANTE, {
            "calibracion": {"abierta": self.abierta, "cerrada": self.cerrada},
            "senas": self.senas,
        })

    def calibrado(self):
        if not self.abierta or not self.cerrada:
            return False
        return all(abs(c - a) >= DIFERENCIA_MINIMA for a, c in zip(self.abierta, self.cerrada))

    def vector(self, datos):
        if not self.calibrado() or not datos.get("mpu_ok"):
            return None
        flex = [min(max((f - a) / (c - a), 0.0), 1.0)
                for f, a, c in zip(datos["flex"], self.abierta, self.cerrada)]
        accel = [v / 2.0 for v in datos["accel"]]      # escala aproximada a ±1
        giro = [v / 250.0 for v in datos["gyro"]]      # escala aproximada a ±1
        return np.array(flex + accel + giro, dtype=float)


# ---------------- INTERFAZ ----------------
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title("SIGN GLOVE - Traductor de señas")
        self.geometry("1180x720")

        self.voz = Voz()
        self.serial = LectorSerial()
        self.guante = Guante()
        self.senas_camara = cargar_json(ARCHIVO_CAMARA, {})
        self.frases = cargar_json(ARCHIVO_FRASES, [])

        self.camara = None
        self.manos = mp.solutions.hands.Hands(max_num_hands=1, min_detection_confidence=0.6)
        self.dibujo = mp.solutions.drawing_utils
        self.vector_camara = None
        self.punta_menique = []          # historial para la heurística I/J

        self.candidata, self.cuenta = None, 0
        self.ultima_confirmada = None
        self.letras, self.hora_letra = "", 0.0
        self.grabando, self.muestras = None, []

        self._construir()
        self.after(30, self._ciclo)

    # ----- construcción de la ventana -----
    def _construir(self):
        izq = ctk.CTkFrame(self, width=330)
        izq.pack(side="left", fill="y", padx=10, pady=10)
        der = ctk.CTkFrame(self)
        der.pack(side="right", fill="both", expand=True, padx=10, pady=10)

        ctk.CTkLabel(izq, text="SIGN GLOVE", font=("Arial", 26, "bold")).pack(pady=(10, 14))

        ctk.CTkLabel(izq, text="Conexión ESP32").pack(anchor="w", padx=12)
        self.combo = ctk.CTkComboBox(izq, values=self._puertos(), width=200)
        self.combo.pack(padx=12, pady=4, anchor="w")
        fila = ctk.CTkFrame(izq, fg_color="transparent")
        fila.pack(padx=12, pady=4, anchor="w")
        ctk.CTkButton(fila, text="Actualizar", width=95, command=self._actualizar_puertos).pack(side="left", padx=2)
        ctk.CTkButton(fila, text="Conectar", width=95, fg_color="#2E7D32", command=self._conectar).pack(side="left", padx=2)
        ctk.CTkButton(fila, text="Desconectar", width=95, fg_color="#C62828", command=self._desconectar).pack(side="left", padx=2)

        ctk.CTkLabel(izq, text="Modo de reconocimiento").pack(anchor="w", padx=12, pady=(14, 0))
        self.modo = ctk.CTkSegmentedButton(izq, values=["Cámara", "Guante", "Híbrido"])
        self.modo.set("Cámara")
        self.modo.pack(padx=12, pady=4, fill="x")
        ctk.CTkButton(izq, text="Iniciar / detener cámara", command=self._alternar_camara).pack(padx=12, pady=4, fill="x")

        ctk.CTkLabel(izq, text="Calibración del guante").pack(anchor="w", padx=12, pady=(14, 0))
        fila2 = ctk.CTkFrame(izq, fg_color="transparent")
        fila2.pack(padx=12, pady=4, fill="x")
        ctk.CTkButton(fila2, text="Mano abierta", command=lambda: self._calibrar("abierta")).pack(side="left", expand=True, padx=2)
        ctk.CTkButton(fila2, text="Mano cerrada", command=lambda: self._calibrar("cerrada")).pack(side="left", expand=True, padx=2)

        ctk.CTkLabel(izq, text="Aprendizaje").pack(anchor="w", padx=12, pady=(14, 0))
        self.entrada = ctk.CTkEntry(izq, placeholder_text="Palabra o letra")
        self.entrada.pack(padx=12, pady=4, fill="x")
        ctk.CTkButton(izq, text="+ Agregar seña", command=self._agregar).pack(padx=12, pady=4, fill="x")
        ctk.CTkButton(izq, text="Palabras aprendidas", command=self._ver_palabras).pack(padx=12, pady=4, fill="x")

        self.estado = ctk.CTkLabel(izq, text="Sin conexión", wraplength=290, justify="left")
        self.estado.pack(padx=12, pady=16, anchor="w")

        self.video = ctk.CTkLabel(der, text="Cámara detenida", width=640, height=360)
        self.video.pack(pady=8)
        self.lecturas = ctk.CTkLabel(der, text="Flex: -   |   MPU6050: sin datos", font=("Consolas", 14))
        self.lecturas.pack(pady=4)
        self.texto = ctk.CTkLabel(der, text="—", font=("Arial", 44, "bold"))
        self.texto.pack(pady=8)

        self.frase = ctk.CTkTextbox(der, height=70, font=("Arial", 18))
        self.frase.pack(padx=12, pady=4, fill="x")
        fila3 = ctk.CTkFrame(der, fg_color="transparent")
        fila3.pack(pady=4)
        ctk.CTkButton(fila3, text="Hablar frase", command=self._hablar_frase).pack(side="left", padx=4)
        ctk.CTkButton(fila3, text="Guardar frase", command=self._guardar_frase).pack(side="left", padx=4)
        ctk.CTkButton(fila3, text="Borrar", command=lambda: self.frase.delete("1.0", "end")).pack(side="left", padx=4)

    # ----- conexión -----
    def _puertos(self):
        nombres = [p.device for p in serial.tools.list_ports.comports()]
        return nombres or ["Sin puertos"]

    def _actualizar_puertos(self):
        self.combo.configure(values=self._puertos())

    def _conectar(self):
        try:
            self.serial.conectar(self.combo.get())
            self.estado.configure(text=f"Conectado a {self.combo.get()}")
        except serial.SerialException as e:
            messagebox.showerror("Conexión", f"No se pudo abrir el puerto:\n{e}")

    def _desconectar(self):
        self.serial.desconectar()
        self.estado.configure(text="Desconectado")

    # ----- cámara -----
    def _alternar_camara(self):
        if self.camara:
            self.camara.release()
            self.camara = None
            self.video.configure(image=None, text="Cámara detenida")
        else:
            self.camara = cv2.VideoCapture(0)

    def _procesar_camara(self):
        self.vector_camara = None
        ok, cuadro = self.camara.read()
        if not ok:
            return
        cuadro = cv2.flip(cuadro, 1)
        resultado = self.manos.process(cv2.cvtColor(cuadro, cv2.COLOR_BGR2RGB))
        if resultado.multi_hand_landmarks:
            mano = resultado.multi_hand_landmarks[0]
            self.dibujo.draw_landmarks(cuadro, mano, mp.solutions.hands.HAND_CONNECTIONS)
            puntos = [(p.x, p.y, p.z) for p in mano.landmark]
            self.vector_camara = normalizar_mano(puntos)
            self.punta_menique = (self.punta_menique + [puntos[20][:2]])[-15:]
        imagen = Image.fromarray(cv2.cvtColor(cuadro, cv2.COLOR_BGR2RGB))
        foto = ctk.CTkImage(imagen, size=(640, 360))
        self.video.configure(image=foto, text="")
        self.video.image = foto

    # ----- calibración y aprendizaje -----
    def _calibrar(self, extremo):
        if not self.serial.reciente():
            messagebox.showwarning("Calibración", "No hay datos recientes del guante.")
            return
        lecturas = []
        fin = time.time() + 1.5
        while time.time() < fin:
            lecturas.append(self.serial.ultimo["flex"])
            self.update()
            time.sleep(0.05)
        valores = np.mean(lecturas, axis=0).round().astype(int).tolist()
        setattr(self.guante, extremo, valores)
        self.guante.guardar()
        aviso = "Calibración válida." if self.guante.calibrado() else "Falta el otro extremo o la diferencia es menor a 10."
        self.estado.configure(text=f"Mano {extremo}: {valores}\n{aviso}")

    def _agregar(self):
        palabra = self.entrada.get().strip().upper()
        if not palabra:
            messagebox.showwarning("Aprendizaje", "Escribe la palabra o letra primero.")
            return
        self.grabando, self.muestras = palabra, []
        self.estado.configure(text=f"Grabando '{palabra}': mantén la seña...")

    def _grabar_muestra(self, v_cam, v_guante):
        modo = self.modo.get()
        if modo in ("Cámara", "Híbrido") and v_cam is not None:
            self.muestras.append(("camara", v_cam.tolist()))
        if modo in ("Guante", "Híbrido") and v_guante is not None:
            self.muestras.append(("guante", v_guante.tolist()))
        if len(self.muestras) >= MUESTRAS_POR_SENA:
            for fuente, m in self.muestras:
                destino = self.senas_camara if fuente == "camara" else self.guante.senas
                destino.setdefault(self.grabando, []).append(m)
            guardar_json(ARCHIVO_CAMARA, self.senas_camara)
            self.guante.guardar()
            self.estado.configure(text=f"Seña '{self.grabando}' guardada.")
            self.grabando = None

    def _ver_palabras(self):
        ventana = ctk.CTkToplevel(self)
        ventana.title("Palabras aprendidas")
        ventana.geometry("360x420")
        lista = ctk.CTkScrollableFrame(ventana)
        lista.pack(fill="both", expand=True, padx=10, pady=10)
        palabras = sorted(set(self.senas_camara) | set(self.guante.senas))
        if not palabras:
            ctk.CTkLabel(lista, text="Todavía no hay palabras.").pack(pady=10)
        for p in palabras:
            fila = ctk.CTkFrame(lista)
            fila.pack(fill="x", pady=2)
            ctk.CTkLabel(fila, text=p).pack(side="left", padx=8)
            ctk.CTkButton(fila, text="Eliminar", width=80, fg_color="#C62828",
                          command=lambda p=p, v=ventana: self._eliminar(p, v)).pack(side="right", padx=4)

    def _eliminar(self, palabra, ventana):
        if messagebox.askyesno("Eliminar", f"¿Eliminar la seña '{palabra}'?"):
            self.senas_camara.pop(palabra, None)
            self.guante.senas.pop(palabra, None)
            guardar_json(ARCHIVO_CAMARA, self.senas_camara)
            self.guante.guardar()
            ventana.destroy()
            self._ver_palabras()

    # ----- frases -----
    def _hablar_frase(self):
        self.voz.decir(self.frase.get("1.0", "end").strip())

    def _guardar_frase(self):
        texto = self.frase.get("1.0", "end").strip()
        if texto:
            self.frases.append(texto)
            guardar_json(ARCHIVO_FRASES, self.frases)
            self.estado.configure(text="Frase guardada.")

    # ----- confirmación y salida -----
    def _distinguir_i_j(self, palabra, datos):
        """Heurística: la I con movimiento del meñique o giro rápido se toma como J."""
        if palabra != "I":
            return palabra
        movimiento = 0.0
        if len(self.punta_menique) > 5:
            pts = np.array(self.punta_menique)
            movimiento = float(np.linalg.norm(pts[-1] - pts[0]))
        giro = np.linalg.norm(datos["gyro"]) if datos and datos.get("mpu_ok") else 0.0
        return "J" if movimiento > 0.08 or giro > GIRO_J else "I"

    def _confirmar(self, palabra):
        if palabra != self.candidata:
            self.candidata, self.cuenta = palabra, 0
            return
        self.cuenta += 1
        if palabra is None:                          # mano en reposo: se puede repetir la última seña
            if self.cuenta >= CONFIRMACIONES:
                self.ultima_confirmada = None
            return
        if self.cuenta != CONFIRMACIONES or palabra is None or palabra == self.ultima_confirmada:
            return
        self.ultima_confirmada = palabra
        self.texto.configure(text=palabra)
        if len(palabra) == 1:                       # letra: se acumula para deletrear
            self.letras += palabra
            self.hora_letra = time.time()
        else:                                       # palabra completa
            self.frase.insert("end", palabra + " ")
            self.voz.decir(palabra)

    def _revisar_deletreo(self):
        if self.letras and time.time() - self.hora_letra > ESPERA_DELETREO:
            self.frase.insert("end", self.letras + " ")
            self.voz.decir(self.letras)
            self.letras = ""

    # ----- ciclo principal -----
    def _ciclo(self):
        if self.camara:
            self._procesar_camara()

        datos = self.serial.ultimo if self.serial.reciente() else None
        v_guante = self.guante.vector(datos) if datos else None
        if datos:
            mpu = "datos válidos" if datos.get("mpu_ok") else "sin datos"
            self.lecturas.configure(text=f"Flex: {datos['flex']}   |   MPU6050: {mpu}")

        if self.grabando:
            self._grabar_muestra(self.vector_camara, v_guante)
        else:
            modo = self.modo.get()
            r_cam = comparar(self.vector_camara, self.senas_camara, UMBRAL_CAMARA, "promedio")[0] \
                if self.vector_camara is not None else None
            r_gua = comparar(v_guante, self.guante.senas, UMBRAL_GUANTE, "cuadratica")[0] \
                if v_guante is not None else None
            if modo == "Cámara":
                resultado = r_cam
            elif modo == "Guante":
                resultado = r_gua
            else:                                   # híbrido: las dos fuentes deben coincidir
                resultado = r_cam if r_cam is not None and r_cam == r_gua else None
            if resultado:
                resultado = self._distinguir_i_j(resultado, datos)
            self._confirmar(resultado)
            self._revisar_deletreo()

        self.after(30, self._ciclo)


if __name__ == "__main__":
    App().mainloop()
