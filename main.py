from kivy.app import App
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.screenmanager import ScreenManager, Screen, SlideTransition
from kivy.uix.popup import Popup
from kivy.lang import Builder
from kivy.uix.boxlayout import BoxLayout
import serial
import random
import serial.tools.list_ports
import math
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.dropdown import DropDown
from kivy_garden.matplotlib.backend_kivyagg import FigureCanvasKivyAgg
from kivy.properties import StringProperty, BooleanProperty, ObjectProperty, ListProperty
import matplotlib.pyplot as plt
from collections import deque
import time, threading
import queue
from kivy.clock import Clock
import os
import csv
import neurokit2 as nk
import tensorflow as tf
from kivy.core.audio import SoundLoader
import numpy as np


def compute_heart_rate_from_adc(adc_samples):

    if not adc_samples:
        return None
    adc_samples = nk.ecg_clean(adc_samples, sampling_rate=128)
    peaks, info = nk.ecg_peaks(adc_samples, sampling_rate=128)
    hr = nk.ecg_rate(peaks, sampling_rate=128, desired_length = 1)

    return (float(hr), adc_samples)


class UART:
    """Thread-safe wrapper around serial.Serial providing a small API used by the app.

    Methods are safe to call from multiple threads (writes protected by a lock).
    """
    def __init__(self):
        self._ser = None
        self._lock = threading.Lock()

    def open(self, port, baudrate, timeout=1):
        # close previous if open
        try:
            self.close()
        except Exception:
            pass
        self._ser = serial.Serial(port, int(baudrate), timeout=timeout)

    def close(self):
        try:
            if self._ser is not None and getattr(self._ser, 'is_open', False):
                self._ser.close()
        finally:
            self._ser = None

    def write(self, data: bytes):
        if self._ser is None:
            raise serial.SerialException("UART not open")
        with self._lock:
            return self._ser.write(data)

    def readline(self):
        if self._ser is None:
            raise serial.SerialException("UART not open")
        with self._lock:
            return self._ser.readline()

    @property
    def in_waiting(self):
        """Return number of bytes waiting to be read on the underlying serial port (0 if closed)."""
        if self._ser is None:
            return 0
        return getattr(self._ser, 'in_waiting', 0)

    @property
    def is_open(self):
        """True if the underlying serial is open."""
        return self._ser is not None and getattr(self._ser, 'is_open', False)


#string UART
# !ooooooo-bbbbbbb-p-c-eeeeeeee(x1280 x2)? |||porque el electro son 1200 muesttras de 16 bits y uart solo puede mandar 16 'segun martin'
# oxigeno-bateria-panico-caida-electro

#! Globales

PORT = "COM10"   # Cambiar según corresponda
BAUD = 9600

# store latest ADC arrays per device id
DEVICE_ADC = {}
# map device id -> graph widget
DEVICE_GRAPHS = {}
# map device id -> UI widget references (for dynamic devices added at runtime)
DEVICE_UI_MAP = {}
# map device id -> detail widgets (created per-device, inserted into a popup on demand)
DEVICE_DETAILS = {}

class PantallaPrincipal(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.nombre_contacto = []
        self.valores = [0, 10, 20, 30, 40]  # valores iniciales
        self.alerta_dispositivo1=[1,5,8]

    def set_uart_status(self, text):

        try:
            Clock.schedule_once(lambda dt: setattr(self.ids.get('uart_status'), 'text', text) if self.ids.get('uart_status') is not None else None)
        except Exception:
            pass


    def update_labels(self, dt):

        # actualizamos cada label según su id
        self.ids.ox1.text = f"Oxigenación: {self.valores[0]}"
        self.ids.ox2.text = f"Oxigenación: {self.valores[1]}"
        self.ids.ox3.text = f"Oxigenación: {self.valores[2]}"
        self.ids.pul1.text = f"Pulso: {self.valores[0]}"
        self.ids.pul2.text = f"Pulso: {self.valores[1]}"
        self.ids.pul3.text = f"Pulso: {self.valores[2]}"
        self.ids.pre1.text = f"Presión: {self.valores[0]}"
        self.ids.pre2.text = f"Presión: {self.valores[1]}"
        self.ids.pre3.text = f"Presión: {self.valores[2]}"
            
    def alertas(self):
        popup = ventanitaAlerta(padre=self)
        popup.open()

    def abrir_emergente(self):
        popup = ventanitaEmerg(padre=self)
        popup.open()
    #.......................................
    def mostrar_mas_informacion(self):
        # Cambiamos la pantalla usando el ScreenManager padre
        print("holu")
        self.manager.current = "secundaria"

    def mostrar_mas_informacion2(self):
        # Cambiamos la pantalla usando el ScreenManager padre
        self.manager.current = "tercera"
        
    def mostrar_mas_informacion3(self):
        # Cambiamos la pantalla usando el ScreenManager padre
        self.manager.current = "cuarta"
    #.......................................
    def actualizar_tabla(self):
        tabla = self.ids.tabla_contactos
        tabla.clear_widgets()  # Limpia el contenido actual
 
        for contacto in self.nombre_contacto:
            texto_fila = Label(text=contacto)

            #Creo un objeto de class Button
            boton_eliminar = Button(text="Eliminar", on_press=self.eliminar_contacto)
            #A ese objeto le agrego un atributo "contacto" para poder acceder desde el metodo "eliminar contacto"
            boton_eliminar.contacto = contacto

            tabla.add_widget(texto_fila)
            tabla.add_widget(boton_eliminar)
    
    def cargar_datos(self):

        try:
            vol_path = '/Volumes/biobit'
            if not os.path.exists(vol_path):
                Popup(title="Unidad no encontrada",
                    content=Label(text="No se encontró la unidad 'biobit' en /Volumes."),
                    size_hint=(0.6, 0.3)).open()
                return

            ecg_path = os.path.join(vol_path, 'ecg.csv')
            spo2_path = os.path.join(vol_path, 'spo2.csv')

            chosen = None
            if os.path.exists(ecg_path):
                chosen = ecg_path
            elif os.path.exists(spo2_path):
                chosen = spo2_path

            if not chosen:
                Popup(title="Archivo no encontrado",
                    content=Label(text="No se encontró ecg.csv ni spo2.csv en la unidad 'biobit'."),
                    size_hint=(0.6, 0.3)).open()
                return

            # Read the CSV and take the first column as y-values, ignoring sample numbers
            y_values = []
            with open(chosen, 'r', newline='') as fh:
                reader = csv.reader(fh)
                for row in reader:
                    if not row:
                        continue
                    # first column expected to be the y value
                    try:
                        v = float(row[0])
                    except Exception:
                        # skip header or malformed rows
                        continue
                    y_values.append(v)

            if not y_values:
                Popup(title="Sin datos",
                    content=Label(text=f"No se encontraron valores numéricos en {os.path.basename(chosen)}."),
                    size_hint=(0.6, 0.3)).open()
                return

            # Create a Matplotlib figure and show inside a Popup
            fig, ax = plt.subplots()
            ax.plot(list(range(len(y_values))), y_values, color='magenta' if 'ecg' in os.path.basename(chosen).lower() else 'green')
            ax.set_title(os.path.basename(chosen))
            ax.set_xlabel('Muestras')
            ax.set_ylabel('Valor')
            ax.grid(True, linestyle='--', linewidth=0.4)

            content = BoxLayout(orientation='vertical')
            content.add_widget(Label(text=f'Archivo: {os.path.basename(chosen)}', size_hint_y=None, height=30))
            canvas = FigureCanvasKivyAgg(fig)
            content.add_widget(canvas)

            popup = Popup(title='Cargar datos desde biobit', content=content, size_hint=(0.9, 0.9))
            popup.open()
        except Exception as e:
            Popup(title='Error', content=Label(text=str(e)), size_hint=(0.6, 0.3)).open()

        @property
        def in_waiting(self):
            if self._ser is None:
                return 0
            return getattr(self._ser, 'in_waiting', 0)

        @property
        def is_open(self):
            return self._ser is not None and getattr(self._ser, 'is_open', False)

    def agregar_chabon(self, nombre, device_id=None, edad='-'):
        # assign device_id automatically if not provided: choose smallest positive int >=1 not used
        try:
            if device_id is None:
                # gather used ids from UI map and graphs
                used = set()
                try:
                    used.update(k for k in DEVICE_UI_MAP.keys() if isinstance(k, int))
                except Exception:
                    pass
                try:
                    used.update(k for k in DEVICE_GRAPHS.keys() if isinstance(k, int))
                except Exception:
                    pass
                # find smallest missing positive integer starting at 1
                candidate = 1
                while candidate in used:
                    candidate += 1
                device_id = candidate
        except Exception:
            # fallback
            device_id = device_id or 1

        grid = self.ids.grid_rects

        # Crear tarjeta del chabón
        box = BoxLayout(orientation="vertical", spacing=5, padding=5, size_hint_y=None)
        box.height = 250

        # Fondo con borde redondeado
        with box.canvas.before:
            from kivy.graphics import Color, RoundedRectangle
            Color(0.416, 0.624, 0.710, 1)
            box.bg = RoundedRectangle(pos=box.pos, size=box.size, radius=[10,])
            # actualizar tamaño al redimensionar
            box.bind(pos=lambda inst, val: setattr(box.bg, 'pos', inst.pos))
            box.bind(size=lambda inst, val: setattr(box.bg, 'size', inst.size))

        # Labels del chabón (keep references so we can update them later for dynamic devices)
        name_label = Label(text=f"Nombre: {nombre}", bold=True, size_hint_y=0.5, halign="left", color=(0.180, 0.290, 0.384, 1))
        age_label = Label(text=f"Edad: {edad}", font_size=15, size_hint_y=0.2, halign="left", color=(0.180, 0.290, 0.384, 1))
        ox_label = Label(text="Oxigenación: 99", font_size=15, size_hint_y=0.2, halign="left", color=(0.180, 0.290, 0.384, 1))
        pre_label = Label(text="Presión: 120/80", font_size=15, size_hint_y=0.2, halign="left", color=(0.180, 0.290, 0.384, 1))
        pul_label = Label(text="Pulso: 70", font_size=15, size_hint_y=0.2, halign='left', color=(0.180, 0.290, 0.384, 1))

        box.add_widget(name_label)
        box.add_widget(age_label)
        box.add_widget(ox_label)
        box.add_widget(pre_label)
        box.add_widget(pul_label)

        # attach references on the box so we can reliably find and update these widgets later
        try:
            box.ox_label = ox_label
            box.pulse_label = pul_label
            box.pressure_label = pre_label
            box.name_label = name_label
        except Exception:
            pass

        # Botón + info
        btn = Button(text="+ info", halign='center', size_hint_y=0.25, background_normal="", background_color=(0.64,0.773,0.851,1))
        # bind the button to show detailed info for this device
        try:
            btn.bind(on_release=lambda inst, did=device_id: self.mostrar_info_device(did))
        except Exception:
            pass
        box.add_widget(btn)

        grid.add_widget(box)

        # register the created widgets for dynamic updates under the assigned device_id
        try:
            if device_id is not None:
                # store device_id on box in case callers inspect it later
                box.device_id = device_id
                DEVICE_UI_MAP[device_id] = {
                    'principal_ox': ox_label,
                    'principal_name': name_label,
                    'principal_pulse': pul_label,
                    'principal_pressure': pre_label,
                    'box': box,
                }

                # create a dynamic ECG graph and register it (do not add it to the card UI)
                try:
                    graph = GraficoElectrardiogramaGeneric()
                    # register the graph so incoming ADC samples will be routed to it
                    DEVICE_GRAPHS[device_id] = graph
                except Exception:
                    graph = None

                # create and store a per-device detail Screen using a KV template for consistent styling
                try:
                    # DeviceDetail KV rule moved into `my.kv` (loaded at app start).
                    # The rule is expected to exist as <DeviceDetail@BoxLayout> in `my.kv`.

                    # instantiate the DeviceDetail widget and populate initial texts
                    from kivy.factory import Factory
                    detail_widget = Factory.DeviceDetail()
                    detail_widget.ids.name_label_screen.text = name_label.text
                    detail_widget.ids.lbl_ox.text = ox_label.text
                    detail_widget.ids.lbl_pre.text = pre_label.text
                    detail_widget.ids.lbl_pul.text = pul_label.text

                    # attach graph if available
                    try:
                        if graph is not None:
                            detail_widget.ids.graph_container.add_widget(graph)
                    except Exception:
                        pass

                    # create and add a Screen for this device
                    screen_name = f"device_{device_id}"
                    detail_screen = Screen(name=screen_name)
                    detail_screen.add_widget(detail_widget)
                    try:
                        app = App.get_running_app()
                        if app and hasattr(app, 'root') and app.root:
                            if not any(s.name == screen_name for s in getattr(app.root, 'screens', [])):
                                app.root.add_widget(detail_screen)
                    except Exception:
                        pass

                    # bind buttons
                    try:
                        detail_widget.ids.back_btn.bind(on_release=lambda inst: setattr(App.get_running_app().root, 'current', 'principal'))
                        detail_widget.ids.btn_menu.bind(on_release=lambda inst: setattr(App.get_running_app().root, 'current', 'principal'))
                        # Bind the cargar button to load CSV data from a volume named 'biobit'
                        detail_widget.ids.btn_cargar.bind(on_release=lambda inst, dw=detail_widget: self.cargar_datos())
                        detail_widget.ids.btn_config.bind(on_release=lambda inst: ventanitaPuerto(padre=App.get_running_app().root.get_screen('principal')).open())
                    except Exception:
                        pass

                    DEVICE_DETAILS[device_id] = {
                        'widget': detail_widget,
                        'screen_name': screen_name,
                        'name_label': name_label,
                        'ox_label': ox_label,
                        'pulse_label': pul_label,
                        'pre_label': pre_label,
                        'graph_container': detail_widget.ids.graph_container,
                        'screen_labels': {
                            'lbl_ox': detail_widget.ids.lbl_ox,
                            'lbl_pul': detail_widget.ids.lbl_pul,
                            'lbl_pre': detail_widget.ids.lbl_pre,
                            'lbl_bat': detail_widget.ids.lbl_bat,
                            'name_label_screen': detail_widget.ids.name_label_screen,
                        }
                    }
                except Exception:
                    pass

                # update any spinners (including those in screens and popups) that may list devices
                try:
                    app = App.get_running_app()
                    if app and hasattr(app, 'root') and app.root:
                        vals = [str(d) for d in sorted(DEVICE_UI_MAP.keys())]
                        # walk the widget tree to find any widget with an ids dict that contains spinner_dispositivo
                        try:
                            for widget in app.root.walk():
                                try:
                                    if hasattr(widget, 'ids') and 'spinner_dispositivo' in widget.ids:
                                        sp = widget.ids.get('spinner_dispositivo')
                                        if sp is not None:
                                            sp.values = vals if vals else []
                                            if vals and (not sp.text or sp.text not in sp.values):
                                                sp.text = vals[0]
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass
        except Exception:
            pass

    def eliminar_contacto(self, boton): 
        contacto = boton.contacto  # tomamos el contacto que agregamos como atributo
        self.nombre_contacto.remove(contacto)
        self.actualizar_tabla()

    def puertos(self):
        popup = ventanitaPuerto(padre=self)
        popup.open()

    def open_uart_config_popup(self):

        try:
            vp = ventanitaPuerto(padre=self)
            vp.open_config_popup()
        except Exception as e:
            print(f"Error opening UART config: {e}")

    def mostrar_info_device(self, device_id):

        try:
            # Prefer showing a small popup with the device values so dynamic devices are always correct
            mapped = DEVICE_UI_MAP.get(device_id)
            name = "Desconocido"
            ox_text = None
            pulse_text = None
            pressure_text = None
            if mapped:
                try:
                    box = mapped.get('box')
                    if box is not None:
                        name = getattr(box, 'name_label').text if hasattr(box, 'name_label') else name
                        ox_text = getattr(box, 'ox_label').text if hasattr(box, 'ox_label') else None
                        pulse_text = getattr(box, 'pulse_label').text if hasattr(box, 'pulse_label') else None
                        pressure_text = getattr(box, 'pressure_label').text if hasattr(box, 'pressure_label') else None
                except Exception:
                    pass

            content = BoxLayout(orientation='vertical', spacing=10, padding=10)
            try:
                content.add_widget(Label(text=f"{name}", font_size=20, bold=True))
                content.add_widget(Label(text=ox_text or "Oxigenación: --"))
                content.add_widget(Label(text=pulse_text or "Pulso: --"))
                content.add_widget(Label(text=pressure_text or "Presión: --"))
            except Exception:
                pass

            # If we have a stored detail widget, reuse it (attach its graph as needed) and show it in a popup
            details = DEVICE_DETAILS.get(device_id)
            if details and isinstance(details.get('widget'), BoxLayout):
                try:
                    # attach registered graph if not already present
                    graph = DEVICE_GRAPHS.get(device_id)
                    if graph is not None:
                        try:
                            # move graph to the detail's container
                            parent = getattr(graph, 'parent', None)
                            if parent is not None and hasattr(parent, 'remove_widget'):
                                try:
                                    parent.remove_widget(graph)
                                except Exception:
                                    pass
                            gc = details.get('graph_container')
                            if gc is not None:
                                try:
                                    # if graph isn't already child, add it
                                    if graph not in gc.children:
                                        gc.add_widget(graph)
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass

                # navigate to the device's screen if it exists in the ScreenManager
                screen_name = details.get('screen_name')
                try:
                    app = App.get_running_app()
                    if app and hasattr(app, 'root') and app.root and screen_name:
                        # switch to the device screen
                        try:
                            app.root.current = screen_name
                            return
                        except Exception:
                            pass
                except Exception:
                    pass
                # fallback: show as popup if navigation fails
                popup = Popup(title=f"Información dispositivo {device_id}", content=details['widget'], size_hint=(0.8, 0.8))
                popup.open()
            else:
                popup = Popup(title=f"Información dispositivo {device_id}", content=content, size_hint=(0.6, 0.5))
                popup.open()
        except Exception:
            pass

    def conectar(self):
        # Use UART wrapper instead of opening serial.Serial directly
        puerto = self.ids.com_elegido.text.strip().split(":")[-1].strip()
        baud = self.ids.baud_elegido.text.strip().split(":")[-1].strip()

        if puerto == "PUERTO" or baud == "BAUD RATE":
            print("Seleccioná puerto y baudrate válidos")
            return

        try:
            # create/open UART wrapper
            if not hasattr(self, 'uart') or self.uart is None:
                self.uart = UART()
            self.uart.open(puerto, int(baud))
            print(f"Conectado a {puerto} a {baud} baudios")
        except Exception as e:
            print(f"Error al conectar: {e}")


#--------------------------------------------------------------

# Diccionario de alertas
MENSAJES_ALERTA = {
    1: "Paced and normal beat",
    2: "Paced",
    3: "Nodal (junctional) escape beat",
    4: "Fusion of ventricular and normal beat",
    5: "Aberrated atrial premature beat",
    6: "Atrial premature beat",
    7: "Nodal (junctional) premature beat",
    8: "Right bundle branch block beat",
    9: "Left bundle branch block beat",
    10: "Ventricular escape beat",
    11: "Premature ventricular contraction",
    12: "Fibrilación ventricular",
    13: "Apnea",
    14: "Apnea severa",
    15: "Taquicardia",
    16: "Taquicardia severa",
    17: "Bradicardia",
    18: "Bradicardia severa"
}

class ventanitaAlerta(Popup): #TODO ADD ID TO THIS
    def __init__(self, padre=None, **kwargs):
        super().__init__(**kwargs)
        self.padre = padre

        layout = self.ids.layout_alertas

        if not self.padre.alerta_dispositivo1:
            layout.add_widget(Label(text="No hay alertas"))
        else:
            mensaje = MENSAJES_ALERTA.get(self.padre.alerta_dispositivo1, "Alerta desconocida")
            layout.add_widget(Label(text=f"Alerta {self.padre.alerta_dispositivo1}: {mensaje}", font_size=18))
            if self.padre.alerta_dispositivo1 >= 4 and self.padre.alerta_dispositivo1 <= 8:
                sound = SoundLoader.load('yellow.mp3')
                if sound:
                    sound.play()
            elif self.padre.alerta_dispositivo1 > 8:
                sound = SoundLoader.load('red.mp3')
                if sound:
                    sound.play()
    def cerrar(self, *args):
        self.dismiss()

#--------------------------------------------------------------



class ventanitaPuerto(Popup):
    from kivy.uix.spinner import Spinner
    padre = ObjectProperty(None)  
    wifi_nombre = StringProperty("")
    wifi_contra = StringProperty("")
    dispositivo = StringProperty("")
    opcion_extra = StringProperty("")  # Tiempo de transmision
    periferico_on = BooleanProperty(False)
    datos_guardados = ListProperty([])

    reader = None
    uart = None  
    alerta_dispositivo1 = None

    def guardar_datos(self):
        # 🔹 tomamos los valores directamente de los TextInputs y demás widgets
        self.wifi_nombre = self.ids.wifi_nombre.text.strip()
        self.wifi_contra = self.ids.wifi_contra.text.strip()
        self.dispositivo = self.ids.spinner_dispositivo.text.strip()
        self.opcion_extra = self.ids.tiempo_transmision.text.strip()
        self.periferico_on = self.ids.switch_perifericos.active

        # 🔹 guardamos datos como ya hacías
        self.datos_guardados = [
            f"WiFi: {self.wifi_nombre}",
            f"Contraseña: {self.wifi_contra}",
            f"Dispositivo: {self.dispositivo}",
            f"Tiempo de transmisión: {self.opcion_extra}",
            f"Periféricos activos: {'Sí' if self.periferico_on else 'No'}"
        ]
        print(" Datos guardados:", self.datos_guardados)

        # 🔹 enviamos la trama por UART
        self.enviar_trama()

        self.dismiss()

    def on_open(self):

        try:
            app = App.get_running_app()
            # Collect names for built-in devices (1..3) from the principal screen if present
            builtin_names = []
            try:
                if app and app.root:
                    principal = app.root.get_screen('principal')
                    grid = getattr(principal.ids, 'grid_rects', None) if principal and hasattr(principal, 'ids') else None
                    if grid is None:
                        grid = principal.ids.get('grid_rects') if principal and hasattr(principal, 'ids') else None
                    if grid is not None:
                        # grid.children contains the card boxes; iterate top-to-bottom
                        boxes = list(grid.children)[::-1]
                        for box in boxes:
                            # look for a Label whose text starts with 'Nombre'
                            name_found = None
                            try:
                                for w in getattr(box, 'children', []):
                                    if isinstance(w, Label) and w.text and 'Nombre' in w.text:
                                        # text like 'Nombre: Lionel Messi'
                                        parts = w.text.split(':', 1)
                                        if len(parts) > 1:
                                            name_found = parts[1].strip()
                                        else:
                                            name_found = w.text.strip()
                                        break
                            except Exception:
                                pass
                            if name_found:
                                builtin_names.append(name_found)
                            if len(builtin_names) >= 3:
                                break
            except Exception:
                pass

            vals = []
            # include first three devices with names (or defaults)
            for i in range(1, 4):
                nm = None
                try:
                    # if a dynamic registration exists for this id, prefer it
                    mapped = DEVICE_UI_MAP.get(i)
                    if mapped and mapped.get('principal_name') is not None:
                        nm_w = mapped.get('principal_name')
                        if hasattr(nm_w, 'text'):
                            nm = nm_w.text.replace('Nombre:', '').strip()
                except Exception:
                    nm = None
                if not nm:
                    try:
                        nm = builtin_names[i-1]
                    except Exception:
                        nm = f"Dispositivo {i}"
                vals.append(f"{i} — {nm}")

            # include dynamically added devices beyond 3
            for did in sorted(DEVICE_UI_MAP.keys()):
                if did in (1, 2, 3):
                    continue
                try:
                    info = DEVICE_UI_MAP.get(did, {})
                    name_widget = info.get('principal_name')
                    if name_widget and hasattr(name_widget, 'text'):
                        name = name_widget.text.replace('Nombre:', '').strip()
                    else:
                        # fallback to box.name_label
                        box = info.get('box')
                        name = getattr(box, 'name_label').text.replace('Nombre:', '').strip() if box and hasattr(box, 'name_label') else str(did)
                except Exception:
                    name = str(did)
                vals.append(f"{did} — {name}")

            sp = None
            try:
                sp = self.ids.get('spinner_dispositivo')
            except Exception:
                sp = None
            if sp is not None:
                sp.values = vals if vals else []
                if vals and (not sp.text or sp.text not in sp.values):
                    sp.text = vals[0]
        except Exception:
            pass

    def open_config_popup(self):
        from kivy.uix.spinner import Spinner

        ports = [p.device for p in serial.tools.list_ports.comports()]
        baudrates = ["9600", "19200", "38400", "57600", "115200"]

        layout = BoxLayout(orientation='vertical', padding=15, spacing=10)
        port_spinner = Spinner(text=ports[0] if ports else "No hay puertos", values=ports)
        baud_spinner = 115200
        btn_ok = Button(text="Conectar", size_hint_y=None, height=40)
        btn_cancel = Button(text="Cancelar", size_hint_y=None, height=40)

        layout.add_widget(Label(text="Puerto:"))
        layout.add_widget(port_spinner)
        layout.add_widget(btn_ok)
        layout.add_widget(btn_cancel)

        popup = Popup(title="Configuración UART", content=layout, size_hint=(0.6, 0.5))

        btn_ok.bind(on_release=lambda _: self.start_uart(port_spinner.text, baud_spinner, popup))
        btn_cancel.bind(on_release=popup.dismiss)

        popup.open()

    def start_uart(self, port, baudrate, popup):
        popup.dismiss()

        if self.reader:
            self.reader.stop()

        try:
            # 🔹 creamos colas seguras para pasar datos entre hilo y main thread
            self.uart_queue = queue.Queue(maxsize=200)     # incoming -> main
            self.uart_out_queue = queue.Queue(maxsize=200) # outgoing -> serial

            # 🔹 creamos y abrimos la instancia UART que encapsula serial.Serial
            try:
                self.uart = UART()
                self.uart.open(port, int(baudrate))
            except Exception as e:
                print(f"Error al abrir UART: {e}")
                self.ids.label_status.text = "Error al abrir UART"
                return

            # 🔹 arrancamos el reader pasándole la instancia UART y las colas; el reader pondrá dicts en la cola and leerá out_queue
            self.reader = UARTReader(self.uart, self.update_trama, data_queue=self.uart_queue, out_queue=self.uart_out_queue)
            self.reader.start()

            # 🔹 programamos el sondeo periódico de la cola en el hilo principal (Kivy)
            # Guardamos el evento para poder cancelarlo cuando se detenga el reader
            try:
                # If there was an existing poll event, cancel it first
                if hasattr(self, '_poll_event') and self._poll_event:
                    self._poll_event.cancel()
            except Exception:
                pass
            self._poll_event = Clock.schedule_interval(self._poll_uart, 0.1)

            # update main screen UART status
            try:
                app = App.get_running_app()
                if app and hasattr(app, 'root') and app.root:
                    try:
                        principal = app.root.get_screen('principal')
                        if principal and hasattr(principal, 'set_uart_status'):
                            principal.set_uart_status(f"UART: {port} @ {baudrate}")
                    except Exception:
                        pass
            except Exception:
                pass

        except serial.SerialException as e:
            print(f"Error al conectar: {e}")
            self.ids.label_status.text = "Error al conectar"

    def enviar_trama(self):
        # Determine target device id for this trama.
        target_device = None
        try:
            spinner_text = self.ids.spinner_dispositivo.text.strip() if 'spinner_dispositivo' in self.ids else ''
            # spinner may contain 'N — Name' now; try to extract leading numeric id
            target_device = None
            try:
                import re
                m = re.match(r"^(\d+)", spinner_text)
                if m:
                    target_device = int(m.group(1))
            except Exception:
                target_device = None

            if target_device is None:
                # if spinner contains only a number string (old format), handle that
                if spinner_text.isdigit():
                    target_device = int(spinner_text)
                else:
                    # try to match spinner text to a registered device name (substring match)
                    for did, info in DEVICE_UI_MAP.items():
                        try:
                            name_widget = info.get('principal_name')
                            name_text = None
                            if name_widget and hasattr(name_widget, 'text'):
                                name_text = name_widget.text
                            else:
                                box = info.get('box')
                                if box and hasattr(box, 'name_label'):
                                    name_text = box.name_label.text
                            if name_text and spinner_text in name_text:
                                target_device = did
                                break
                        except Exception:
                            pass
            # fallback: if exactly one device registered, send to that
            if target_device is None and len(DEVICE_UI_MAP) == 1:
                target_device = next(iter(DEVICE_UI_MAP.keys()))
        except Exception:
            target_device = None

        if target_device is None:
            # default to 0 (no device) — encode as zeroed device byte
            device_byte = 0
        else:
            # encode device id into upper 3 bits of a byte as used by parser
            device_byte = ((int(target_device) & 0b1110) << 1) & 0xFF

        c_field = f"{device_byte:02X}"

        # build the ASCII frame including device-identifying byte in the third field
        trama = f"!{self.wifi_nombre}-{self.wifi_contra}-{c_field}-{self.dispositivo}{self.opcion_extra}-{int(self.periferico_on)}?"

        # if we have an outgoing queue for the reader, enqueue the frame so the reader thread will write it
        if hasattr(self, 'uart_out_queue') and self.uart_out_queue is not None:
            try:
                # send as ASCII bytes
                self.uart_out_queue.put_nowait(trama + "\n")
                print(f"Enqueued trama to UART out-queue (device {target_device}): {trama}")
                self.ids.label_trama.text = f"Trama encolada: {trama}"
                return
            except Exception:
                # queue full or other error, fall through to attempt direct write
                pass

        # fallback: if there's a direct uart object, try to write directly
        try:
            if hasattr(self, 'uart') and self.uart and self.uart.is_open:
                self.uart.write((trama + "\n").encode('ascii'))
                print(f"Trama enviada (direct) to device {target_device}: {trama}")
                self.ids.label_trama.text = f"Trama enviada: {trama}"
                return
        except Exception as e:
            print(f"Error al enviar trama (direct): {e}")

        print("No hay conexión UART activa ni out-queue disponible para enviar trama.")

    def update_trama(self, trama):
        Clock.schedule_once(lambda dt: self._update_label(trama))
        print(trama)

    def _update_label(self, trama):
        with open("tramas_guardadas.txt", "a") as f:
            f.write(trama + "\n")

    def _poll_uart(self, dt):

        if not hasattr(self, 'uart_queue') or self.uart_queue is None:
            return

        while True:
            try:
                item = self.uart_queue.get_nowait()
            except Exception:
                break

            # item expected to be a parsed dict produced by UARTReader
            raw = item.get('raw') if isinstance(item, dict) else item
            # Backwards-compatible keys
            pan = False
            if isinstance(item, dict):
                # new protocol fields
                device_id = item.get('device_id')
                pan = item.get('panic', False) or item.get('panico', False)
                fall = item.get('fall', False)
                adc = item.get('adc')
                ox = item.get('ox') if 'ox' in item else item.get('oxigen', item.get('oxygen', None))
                bat = item.get('bat') if 'bat' in item else item.get('battery', None)
            else:
                device_id = None
                fall = False
                adc = None
                ox = None
                bat = None

            # Update the UI via existing update_trama to keep behaviour consistent
            try:
                self.update_trama(raw)
            except Exception:
                pass

            # handle panic on main thread (safe to open popups)
            if pan:
                try:
                    popup = ventanitaPanico(padre=self)
                    popup.open()
                except Exception:
                    pass
            
            #TODO Here put the pulse function
            hr, cleaned_ecg = compute_heart_rate_from_adc(adc)
            if math.isnan(hr):
                hr = 0

            # update UI fields (oxygen/battery) and graphs, and store ADC samples per-device
            app = App.get_running_app()
            if isinstance(device_id, int):
                if ox <= 90 and ox > 88:
                    if self.alerta_dispositivo1 != 13:
                        self.alerta_dispositivo1 = 13
                        popup = ventanitaAlerta(padre = self)
                        popup.open()      
                elif ox <= 88:
                    if self.alerta_dispositivo1 != 14:
                        self.alerta_dispositivo1 = 14
                        popup = ventanitaAlerta(padre = self)
                        popup.open()
                
                if hr >= 130 and hr < 180:
                    if self.alerta_dispositivo1 != 15:
                        self.alerta_dispositivo1 = 15
                        popup = ventanitaAlerta(padre = self)
                        popup.open()
                elif hr >= 180:
                    if self.alerta_dispositivo1 != 16:
                        self.alerta_dispositivo1 = 16
                        popup = ventanitaAlerta(padre = self)
                        popup.open()
                
                if hr <= 40 and hr > 30:
                    if self.alerta_dispositivo1 != 17:
                        self.alerta_dispositivo1 = 17
                        popup = ventanitaAlerta(padre = self)
                        popup.open()
                elif hr <= 30:
                    if self.alerta_dispositivo1 != 18:
                        self.alerta_dispositivo1 = 18
                        popup = ventanitaAlerta(padre = self)
                        popup.open()
                try:
                    # First try dynamic UI mapping
                    mapped = DEVICE_UI_MAP.get(device_id)
                    if mapped:
                        # Prefer updating the box-attached widgets (stored on the box) to ensure the card updates
                        box = mapped.get('box')
                        if box is not None:
                            if hasattr(box, 'ox_label') and ox is not None:
                                box.ox_label.text = f"Oxigenación: {ox}%"
                            if hasattr(box, 'pulse_label') and hr is not None:
                                box.pulse_label.text = f"Pulso: {hr}"
                        
                        # also update any explicitly stored widget refs for compatibility
                        try:
                            ox_widget = mapped.get('principal_ox')
                            if ox_widget and ox is not None:
                                ox_widget.text = f"Oxigenación: {ox}"
                        except Exception:
                            pass
                        try:
                            pulse_widget = mapped.get('principal_pulse')
                            if pulse_widget and ox is not None:
                                pulse_widget.text = f"Pulso: {ox}"
                        except Exception:
                            pass
                    else:
                        # fallback to hardcoded ids for first three devices to preserve existing behaviour
                        if hasattr(app, 'root') and app.root:
                            principal = app.root.get_screen("principal")
                            try:
                                if device_id == 1 and ox is not None:
                                    principal.ids['ox1'].text = f"Oxigenación: {ox}"
                                elif device_id == 2 and ox is not None:
                                    principal.ids['ox2'].text = f"Oxigenación: {ox}"
                                elif device_id == 3 and ox is not None:
                                    principal.ids['ox3'].text = f"Oxigenación: {ox}"
                                
                                match device_id:
                                    case 1:
                                        principal.ids['pul1'].text = f"pulso: {hr}"
                                    case 2:
                                        principal.ids['pul2'].text = f"pulso: {hr}"
                                    case 3:
                                        principal.ids['pul3'].text = f"pulso: {hr}"
                            except Exception:
                                pass

                            # update secondary screens for the first three devices
                            try:
                                screen_map = {
                                    1: ('secundaria', 'User1Bat', 'User1Ox', 'User1Pul'),
                                    2: ('tercera', 'User2Bat', 'User2Ox', 'User2Pul'),
                                    3: ('cuarta', 'User3Bat', 'User3Ox', 'User3Pul'),
                                }
                                if device_id in screen_map:
                                    screen_name, bat_id, ox_id2, pul = screen_map[device_id]
                                    screen = app.root.get_screen(screen_name)
                                    if bat is not None:
                                        try:
                                            screen.ids[bat_id].text = f"Bateria: {bat}"
                                        except Exception:
                                            pass
                                    if ox is not None:
                                        try:
                                            screen.ids[ox_id2].text = f"Oxigenación: {ox}%"
                                        except Exception:
                                            pass
                                    if hr is not None:
                                        screen.ids[pul].text = f"Pulso: {hr}"
                            except Exception:
                                pass

                except Exception:
                    pass

                # graphs: if adc samples exist, update corresponding graph widget
                try:
                    if adc and device_id in DEVICE_GRAPHS:
                        try:
                            DEVICE_GRAPHS[device_id].update_adc_samples(adc)
                        except Exception:
                            pass
                except Exception:
                    pass

                # store ADC samples per-device so graphs or other parts can consume them
                try:
                    if adc:
                        DEVICE_ADC[device_id] = adc
                        print(f"Received {len(adc)} samples for device {device_id}")
                        # compute heart rate from ADC using NeuroKit2 (sampling rate 128 Hz)

                        adc = nk.ecg_clean(adc, sampling_rate = 128)
                        # ensure numpy array shaped (1, 1280, 1)
                        arr = np.array(adc, dtype=np.float32)
                        desired_len = 1280
                        if arr.ndim == 1:
                            if arr.shape[0] < desired_len:
                                pad = desired_len - arr.shape[0]
                                arr = np.pad(arr, (pad, 0), 'constant')
                            elif arr.shape[0] > desired_len:
                                arr = arr[-desired_len:]
                            arr = arr.reshape(1, desired_len, 1)
                        else:
                            # if already has channel dim, try to reshape to (1, desired_len, 1)
                            arr = arr.reshape(1, desired_len, 1)

                        predictions = model.predict(arr)
                        predictions = predictions[0]
                        val = predictions.max()
                        predictions = int(np.where(predictions == val)[0][0])

                        if val < 0.5: #! change this to lower prediction confidence strictness (?
                            predictions = 0


                        if predictions > 0:
                            if self.alerta_dispositivo1 != predictions:
                                self.alerta_dispositivo1 = predictions
                                popup = ventanitaAlerta(padre = self)
                                popup.open()

                        # update any principal pulse widget if present
                        mapped = DEVICE_UI_MAP.get(device_id)
                        if mapped:
                            try:
                                pw = mapped.get('principal_pulse')
                                if pw is not None:
                                    pw.text = f"Pulso: {int(round(hr))}"
                            except Exception:
                                pass
                        else:
                            try:
                                principal = app.root.get_screen('principal')
                                if device_id == 1:
                                    principal.ids['pul1'].text = f"Pulso: {int(round(hr))}"
                                elif device_id == 2:
                                    principal.ids['pul2'].text = f"Pulso: {int(round(hr))}"
                                elif device_id == 3:
                                    principal.ids['pul3'].text = f"Pulso: {int(round(hr))}"
                            except Exception:
                                pass
                        # update detail screen pulse label if present
                        try:
                            details = DEVICE_DETAILS.get(device_id)
                            if details and details.get('pulse_label') is not None:
                                details['pulse_label'].text = f"Pulso: {int(round(hr))}"
                        except Exception:
                            pass
                except Exception:
                    pass
                # update detail widget labels if present (both the hidden detail widget and the device screen labels)
                try:
                    details = DEVICE_DETAILS.get(device_id)
                    if details:
                        try:
                            if details.get('ox_label') is not None and ox is not None:
                                details['ox_label'].text = f"Oxigenación: {ox}"
                        except Exception:
                            pass
                        try:
                            if details.get('pulse_label') is not None and ox is not None:
                                details['pulse_label'].text = f"Pulso: {hr}"
                        except Exception:
                            pass

                        # also update labels on the device screen if present
                        try:
                            mapped_name = None
                            try:
                                mapped_info = DEVICE_UI_MAP.get(device_id)
                                if mapped_info and mapped_info.get('principal_name') is not None:
                                    mapped_name = mapped_info.get('principal_name').text
                            except Exception:
                                mapped_name = None

                            s_lbls = details.get('screen_labels')
                            if s_lbls:
                                try:
                                    if s_lbls.get('lbl_ox') is not None and ox is not None:
                                        s_lbls['lbl_ox'].text = f"Oxigenación: {ox}"
                                except Exception:
                                    pass
                                try:
                                    if s_lbls.get('lbl_pul') is not None and ox is not None:
                                        s_lbls['lbl_pul'].text = f"Latidos por minuto: {ox}"
                                except Exception:
                                    pass
                                try:
                                    if s_lbls.get('lbl_bat') is not None and bat is not None:
                                        s_lbls['lbl_bat'].text = f"Bateria: {bat}"
                                except Exception:
                                    pass
                                try:
                                    if s_lbls.get('name_label_screen') is not None and mapped_name is not None:
                                        s_lbls['name_label_screen'].text = mapped_name
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass


    def stop_reader(self):
        # stop and join reader; cancel the polling event
        if hasattr(self, '_poll_event') and self._poll_event:
            try:
                self._poll_event.cancel()
            except Exception:
                pass
            self._poll_event = None

        if self.reader:
            try:
                self.reader.stop()
            except Exception:
                pass
            self.reader = None
        # close uart wrapper if present
        try:
            if hasattr(self, 'uart') and self.uart is not None:
                try:
                    self.uart.close()
                except Exception:
                    pass
                self.uart = None
        except Exception:
            pass
        # update main screen UART status to disconnected
        try:
            app = App.get_running_app()
            if app and hasattr(app, 'root') and app.root:
                try:
                    principal = app.root.get_screen('principal')
                    if principal and hasattr(principal, 'set_uart_status'):
                        principal.set_uart_status("UART: No conectado")
                except Exception:
                    pass
        except Exception:
            pass

    def cerrar(self):
        self.dismiss()

    # --- testing helper: allow external code to inject a parsed frame dict into the same processing flow
    def handle_parsed_item(self, item):

        try:
            raw = item.get('raw') if isinstance(item, dict) else item
            pan = False
            if isinstance(item, dict):
                device_id = item.get('device_id')
                pan = item.get('panic', False) or item.get('panico', False)
                fall = item.get('fall', False)
                adc = item.get('adc')
                ox = item.get('ox') if 'ox' in item else item.get('oxigen', item.get('oxygen', None))
                bat = item.get('bat') if 'bat' in item else item.get('battery', None)
            else:
                device_id = None
                fall = False
                adc = None
                ox = None
                bat = None
            
            

            with open('tramas_guardadas.txt', 'a') as f:
                if raw:
                    f.write(str(raw) + '\n')

            # handle panic popup
            if pan:
                popup = ventanitaPanico(padre=self)
                popup.open()


            # update UI and graphs similar to _poll_uart
            app = App.get_running_app()
            if isinstance(device_id, int):
                mapped = DEVICE_UI_MAP.get(device_id)
                if mapped:
                    try:
                        ox_widget = mapped.get('principal_ox')
                        if ox_widget and ox is not None:
                            ox_widget.text = f"Oxigenación: {ox}"
                    except Exception:
                        pass
                else:
                    # fallback to principal screen
                    try:
                        principal = app.root.get_screen('principal')
                        if ox is not None:
                            if device_id == 1:
                                principal.ids['ox1'].text = f"Oxigenación: {ox}"
                            elif device_id == 2:
                                principal.ids['ox2'].text = f"Oxigenación: {ox}"
                            elif device_id == 3:
                                principal.ids['ox3'].text = f"Oxigenación: {ox}"
                    except Exception:
                        pass

                # graphs
                try:
                    if adc and device_id in DEVICE_GRAPHS:
                        try:
                            adc = nk.ecg_clean(adc, sampling_rate = 128)
                            arr = np.array(adc, dtype=np.float32)
                            desired_len = 1280
                            if arr.ndim == 1:
                                if arr.shape[0] < desired_len:
                                    pad = desired_len - arr.shape[0]
                                    arr = np.pad(arr, (pad, 0), 'constant')
                                elif arr.shape[0] > desired_len:
                                    arr = arr[-desired_len:]
                                arr = arr.reshape(1, desired_len, 1)
                            else:
                                arr = arr.reshape(1, desired_len, 1)

                            predictions = model.predict(arr)
                            predictions = int(np.asarray(predictions).squeeze())
                        except Exception:
                            predictions = 0

                        if predictions > 0:
                            if self.alerta_dispositivo1 != predictions:
                                self.alerta_dispositivo1 = predictions
                                popup = ventanitaAlerta(padre = self)
                                popup.open()

                        DEVICE_GRAPHS[device_id].update_adc_samples(adc)
                except Exception:
                    pass

                try:
                    if adc:
                        DEVICE_ADC[device_id] = adc
                        # compute heart rate from ADC using NeuroKit2 (sampling rate 128 Hz)
                        try:
                            hr, cleaned_ecg = compute_heart_rate_from_adc(adc)
                        except Exception:
                            hr = None
                        if hr is not None:
                            try:
                                if hr >= 130 and hr < 180:
                                    if self.alerta_dispositivo1 != 15:
                                        self.alerta_dispositivo1 = 15
                                        popup = ventanitaAlerta(padre = self)
                                        popup.open()
                                elif hr >= 180:
                                    if self.alerta_dispositivo1 != 16:
                                        self.alerta_dispositivo1 = 16
                                        popup = ventanitaAlerta(padre = self)
                                        popup.open()
                                mapped = DEVICE_UI_MAP.get(device_id)
                                if mapped:
                                    try:
                                        pw = mapped.get('principal_pulse')
                                        if pw is not None:
                                            pw.text = f"Pulso: {int(round(hr))}"
                                    except Exception:
                                        pass
                                else:
                                    try:
                                        principal = app.root.get_screen('principal')
                                        if device_id == 1:
                                            principal.ids['pul1'].text = f"Pulso: {int(round(hr))}"
                                        elif device_id == 2:
                                            principal.ids['pul2'].text = f"Pulso: {int(round(hr))}"
                                        elif device_id == 3:
                                            principal.ids['pul3'].text = f"Pulso: {int(round(hr))}"
                                    except Exception:
                                        pass
                                try:
                                    details = DEVICE_DETAILS.get(device_id)
                                    if details and details.get('pulse_label') is not None:
                                        details['pulse_label'].text = f"Pulso: {int(round(hr))}"
                                except Exception:
                                    pass
                            except Exception:
                                pass
                except Exception:
                    pass
        except Exception:
            pass

#--------------------------------------------------------------

class ventanitaEmerg(Popup):
    def __init__(self, padre=None, **kwargs):
        super().__init__(**kwargs)
        self.padre = padre

    def aceptar_nuevo_contacto(self, nombre, edad):
            if nombre.strip() != "":
                self.padre.agregar_chabon(nombre)
            self.dismiss()

    def cerrar(self):
        self.dismiss()

#--------------------------------------------------------------

class ventanitaPanico(Popup):
    def __init__(self, padre=None, **kwargs):
        super().__init__(**kwargs)
        self.padre = padre


    def cerrar(self):
        self.dismiss()

#--------------------------------------------------------------

class ventanitaConfiguracion(Popup):
    def __init__(self, padre=None, **kwargs):
        super().__init__(**kwargs)
        self.padre = padre


    def cerrar(self):
        self.dismiss()
#--------------------------------------------------------------

class GraficoElectrardiograma1(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.valores = deque(maxlen=1280)
        self.tiempos = deque(maxlen=1280)
        self.t0 = time.time()

        # Crear figura y ejes
        self.fig, self.ax = plt.subplots()
        self.linea, = self.ax.plot([], [], color='cyan', linewidth=2)

        # Configuración del gráfico estilo ECG
        self.ax.set_title("Electrocardiograma", fontsize=12, fontweight='bold', color='navy')
        self.ax.set_xlabel("Tiempo [s]", fontsize=10)
        self.ax.set_ylabel("Amplitud [V]", fontsize=10)
        self.ax.set_ylim(-4, 4)
        self.ax.set_xlim(0, 10)
        self.ax.grid(True, color='lightgray', linestyle='--', linewidth=0.5)

        # Fondo más parecido a una pantalla de ECG
        self.fig.patch.set_facecolor('#f9f9ff')
        self.ax.set_facecolor('#f0f8ff')

        # Crear canvas de Matplotlib
        self.fig_canvas = FigureCanvasKivyAgg(self.fig)
        self.add_widget(self.fig_canvas)

        # register this graph for device id 1
        try:
            DEVICE_GRAPHS[1] = self
        except Exception:
            pass

        # Actualización periódica del gráfico
        Clock.schedule_interval(self.actualizar_grafico, 0.05)  # más rápido que el de temperatura

    def actualizar_grafico(self, *args):
        """Refresca el gráfico en pantalla"""
        if not self.tiempos:
            return

        # Mantiene la ventana visible de los últimos 5 segundos
        try:
            t0 = self.tiempos[-1] - 10
            self.ax.set_xlim(t0, self.tiempos[-1])
        except Exception:
            pass
      # Actualiza los datos
        self.linea.set_data(self.tiempos, self.valores)
        self.ax.relim()
        self.ax.autoscale_view()

        # Usar la instancia correcta
        self.fig_canvas.draw_idle()

    def update_adc_samples(self, samples):
        samples_to_show = samples[-1280:]
        self.valores = deque(samples_to_show, maxlen=1280)

        times = [i / 128.0 for i in range(len(samples_to_show))]
        self.tiempos = deque(times, maxlen=1280)
        
        #update plot immediately
        self.linea.set_data(self.tiempos, self.valores)
        self.ax.relim()
        self.ax.autoscale_view()
        self.fig_canvas.draw_idle()

#--------------------------------------------------------------

class GraficoElectrardiograma2(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.valores = deque(maxlen=500)  # más puntos porque el ECG tiene más frecuencia
        self.tiempos = deque(maxlen=500)
        self.t0 = time.time()

        # Crear figura y ejes
        self.fig, self.ax = plt.subplots()
        self.linea, = self.ax.plot([], [], color='cyan', linewidth=2)

        # Configuración del gráfico estilo ECG
        self.ax.set_title("Electrocardiograma en tiempo real", fontsize=12, fontweight='bold', color='navy')
        self.ax.set_xlabel("Tiempo [s]", fontsize=10)
        self.ax.set_ylabel("Amplitud [mV]", fontsize=10)
        self.ax.set_ylim(-2, 3)       # rango típico del ECG en milivoltios
        self.ax.set_xlim(0, 5)        # muestra 5 segundos
        self.ax.grid(True, color='lightgray', linestyle='--', linewidth=0.5)

        # Fondo más parecido a una pantalla de ECG
        self.fig.patch.set_facecolor('#f9f9ff')
        self.ax.set_facecolor('#f0f8ff')

        # Crear canvas de Matplotlib
        self.fig_canvas = FigureCanvasKivyAgg(self.fig)
        self.add_widget(self.fig_canvas)

        # Actualización periódica del gráfico
        Clock.schedule_interval(self.actualizar_grafico, 0.05)  # más rápido que el de temperatura

        # register this graph for device id 2
        try:
            DEVICE_GRAPHS[2] = self
        except Exception:
            pass
    
    def actualizar_grafico(self, *args):
        """Refresca el gráfico en pantalla"""
        if not self.tiempos:
            return

        # Mantiene la ventana visible de los últimos 5 segundos
        t0 = self.tiempos[-1] - 5
        self.ax.set_xlim(t0, self.tiempos[-1])
      # Actualiza los datos
        self.linea.set_data(self.tiempos, self.valores)
        self.ax.relim()
        self.ax.autoscale_view()

        # Usar la instancia correcta
        self.fig_canvas.draw_idle()

    def update_adc_samples(self, samples):
        try:
            samples_to_show = samples[-500:]
            self.valores = deque(samples_to_show, maxlen=500)
            self.tiempos = deque(list(range(len(samples_to_show))), maxlen=500)
            self.linea.set_data(self.tiempos, self.valores)
            self.ax.relim()
            self.ax.autoscale_view()
            self.fig_canvas.draw_idle()
        except Exception:
            pass

#--------------------------------------------------------------

class GraficoElectrardiograma3(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.valores = deque(maxlen=500)  # más puntos porque el ECG tiene más frecuencia
        self.tiempos = deque(maxlen=500)
        self.t0 = time.time()

        # Crear figura y ejes
        self.fig, self.ax = plt.subplots()
        self.linea, = self.ax.plot([], [], color='navy', linewidth=2)

        # Configuración del gráfico estilo ECG
        self.ax.set_title("Electrocardiograma en tiempo real", fontsize=12, fontweight='bold', color='navy')
        self.ax.set_xlabel("Tiempo [s]", fontsize=10)
        self.ax.set_ylabel("Amplitud [mV]", fontsize=10)
        self.ax.set_ylim(-2, 3)       # rango típico del ECG en milivoltios
        self.ax.set_xlim(0, 5)        # muestra 5 segundos
        self.ax.grid(True, color='lightgray', linestyle='--', linewidth=0.5)

        # Fondo más parecido a una pantalla de ECG
        self.fig.patch.set_facecolor('#f9f9ff')
        self.ax.set_facecolor('#f0f8ff')

        # Crear canvas de Matplotlib
        self.fig_canvas = FigureCanvasKivyAgg(self.fig)
        self.add_widget(self.fig_canvas)

        # Actualización periódica del gráfico
        Clock.schedule_interval(self.actualizar_grafico, 0.05)  # más rápido que el de temperatura

        # register this graph for device id 3
        try:
            DEVICE_GRAPHS[3] = self
        except Exception:
            pass

    def actualizar_grafico(self, *args):
        """Refresca el gráfico en pantalla"""
        if not self.tiempos:
            return

        # Mantiene la ventana visible de los últimos 5 segundos
        t0 = self.tiempos[-1] - 5
        self.ax.set_xlim(t0, self.tiempos[-1])
        # Actualiza los datos
        self.linea.set_data(self.tiempos, self.valores)
        self.ax.relim()
        self.ax.autoscale_view()

        # Usar la instancia correcta
        self.fig_canvas.draw_idle()

    def update_adc_samples(self, samples):
        try:
            samples_to_show = samples[-500:]
            self.valores = deque(samples_to_show, maxlen=500)
            self.tiempos = deque(list(range(len(samples_to_show))), maxlen=500)
            self.linea.set_data(self.tiempos, self.valores)
            self.ax.relim()
            self.ax.autoscale_view()
            self.fig_canvas.draw_idle()
        except Exception:
            pass


class GraficoElectrardiogramaGeneric(BoxLayout):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.valores = deque(maxlen=500)
        self.tiempos = deque(maxlen=500)
        self.t0 = time.time()

        self.fig, self.ax = plt.subplots()
        self.linea, = self.ax.plot([], [], color='magenta', linewidth=1.5)
        self.ax.set_title("Electrocardiograma", fontsize=12, fontweight='bold', color='navy')
        self.ax.set_xlabel("Tiempo [s]")
        self.ax.set_ylabel("Amplitud")
        self.ax.set_ylim(-2, 3)
        self.ax.set_xlim(0, 5)
        self.ax.grid(True, linestyle='--', linewidth=0.4)

        self.fig_canvas = FigureCanvasKivyAgg(self.fig)
        self.add_widget(self.fig_canvas)

        Clock.schedule_interval(self.actualizar_grafico, 0.05)

    def actualizar_grafico(self, *args):
        if not self.tiempos:
            return
        t0 = self.tiempos[-1] - 5
        self.ax.set_xlim(t0, self.tiempos[-1])
        self.linea.set_data(self.tiempos, self.valores)
        self.ax.relim(); self.ax.autoscale_view()
        self.fig_canvas.draw_idle()

    def update_adc_samples(self, samples):
        try:
            samples_to_show = list(samples[-500:])
            self.valores = deque(samples_to_show, maxlen=500)
            self.tiempos = deque(list(range(len(samples_to_show))), maxlen=500)
            self.linea.set_data(self.tiempos, self.valores)
            self.ax.relim(); self.ax.autoscale_view()
            self.fig_canvas.draw_idle()
        except Exception:
            pass
    """
    def leer_serial(self):
        #Simula una señal ECG básica para pruebas.
        while True:
            t = time.time() - self.t0
            # Señal ECG simulada (ondas + ruido)
            valor = 1.2 * math.sin(2 * math.pi * 1.2 * t) + 0.1 
            if int(t * 5) % 30 == 0:
                valor += 1.5  # simula un pico QRS
            self.tiempos.append(t)
            self.valores.append(valor)
            time.sleep(0.02)
    """
    def actualizar_grafico(self, *args):
        """Refresca el gráfico en pantalla"""
        if not self.tiempos:
            return

        # Mantiene la ventana visible de los últimos 5 segundos
        t0 = self.tiempos[-1] - 5
        self.ax.set_xlim(t0, self.tiempos[-1])
      # Actualiza los datos
        self.linea.set_data(self.tiempos, self.valores)
        self.ax.relim()
        self.ax.autoscale_view()

        # Usar la instancia correcta
        self.fig_canvas.draw_idle()

    def update_adc_samples(self, samples):
        try:
            samples_to_show = samples[-500:]
            self.valores = deque(samples_to_show, maxlen=500)
            self.tiempos = deque(list(range(len(samples_to_show))), maxlen=500)
            self.linea.set_data(self.tiempos, self.valores)
            self.ax.relim()
            self.ax.autoscale_view()
            self.fig_canvas.draw_idle()
        except Exception:
            pass

#--------------------------------------------------------------

class PantallaSecundaria1(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.valores = [0, 10, 20, 30, 40]  # valores iniciales
        #Clock.schedule_interval(self.update_labels, 1)  # cada 1 segundo

    def update_labels(self, dt):
        # modificamos los valores
        for i in range(len(self.valores)):
            self.valores[i] += 1

        # actualizamos cada label según su id
        self.ids.User1Ox.text = f"Oxigenación: {self.valores[0]}"
        self.ids.User1Pul.text = f"Pulso: {self.valores[1]}"
        self.ids.User1Pre.text = f"Presión: {self.valores[2]}"
        self.ids.User1Al.text = f"Alerta: {self.valores[0]}"
        self.ids.User1Bat.text = f"Bateria: {self.valores[1]}"
        self.ids.User1Est.text = f"Estado: {self.valores[2]}"
    

    def on_pre_enter(self):
        # Cada vez que entres a esta pantalla, puedes acceder a la principal
        principal = self.manager.get_screen("principal")

#--------------------------------------------------------------


class PantallaSecundaria2(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.valores = [0, 10, 20, 30, 40]  # valores iniciales
        #Clock.schedule_interval(self.update_labels, 1)  # cada 1 segundo

    def update_labels(self, dt):
        # modificamos los valores
        for i in range(len(self.valores)):
            self.valores[i] += 1

        # actualizamos cada label según su id
        self.ids.User2Ox.text = f"Oxigenación: {self.valores[0]}"
        self.ids.User2Pul.text = f"Pulso: {self.valores[1]}"
        self.ids.User2Pre.text = f"Presión: {self.valores[2]}"
        self.ids.User2Al.text = f"Alerta: {self.valores[0]}"
        self.ids.User2Bat.text = f"Bateria: {self.valores[1]}"
        self.ids.User2Est.text = f"Estado: {self.valores[2]}"

    def on_pre_enter(self):
        # Cada vez que entres a esta pantalla, puedes acceder a la principal
        principal = self.manager.get_screen("principal")


#-----------------------------------------------------------------------


class PantallaSecundaria3(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.valores = [0, 10, 20, 30, 40]  # valores iniciales
        #Clock.schedule_interval(self.update_labels, 1)  # cada 1 segundo

    def update_labels(self, dt):
        # modificamos los valores
        for i in range(len(self.valores)):
            self.valores[i] += 1

        # actualizamos cada label según su id
        self.ids.User3Ox.text = f"Oxigenación: {self.valores[0]}"
        self.ids.User3Pul.text = f"Pulso: {self.valores[1]}"
        self.ids.User3Pre.text = f"Presión: {self.valores[2]}"
        self.ids.User3Al.text = f"Alerta: {self.valores[0]}"
        self.ids.User3Bat.text = f"Bateria: {self.valores[1]}"
        self.ids.User3Est.text = f"Estado: {self.valores[2]}"

    def on_pre_enter(self):
        # Cada vez que entres a esta pantalla, puedes acceder a la principal
        principal = self.manager.get_screen("principal")

#--------------------------------------------

class UARTReader(threading.Thread):
    def __init__(self, uart, callback, data_queue=None, out_queue=None):
        super().__init__(daemon=True)
        # uart: instance of UART wrapper
        self.uart = uart
        self.callback = callback
        self.data_queue = data_queue
        self.out_queue = out_queue
        self.running = True

    def funcion_panico(self):
        print("Panico!!!")
        popup = ventanitaPanico(padre=self)
        popup.open()

    #string UART
    # !oo-bb-p-c-ee...? 
    # oxigeno-bateria-panico-caida-electro

    def run(self):
        try:
            # use provided UART instance for serial I/O
            while self.running:
                # handle incoming
                trama = None
                try:
                    if self.uart and self.uart.in_waiting:
                        raw = self.uart.readline()
                        try:
                            trama = raw.decode('utf-8', errors='ignore').strip()
                        except Exception:
                            trama = None
                    else:
                        trama = None
                except Exception:
                    trama = None

                if trama:
                    # keep backward-compatible callback
                    try:
                        if self.callback:
                            self.callback(trama)
                    except Exception:
                        pass

                    # Parse frame according to protocol: !aa-bb-c-d-eeff...?
                    parsed = {
                        'raw': trama,
                        'device_id': None,
                        'panic': False,
                        'fall': False,
                        'adc': None,
                    }

                    try:
                        s = trama
                        # strip leading '!' and trailing '?'
                        if s.startswith('!'):
                            s = s[1:]
                        if s.endswith('?'):
                            s = s[:-1]

                        parts = s.split('-')
                        if len(parts) >= 5:
                            aa = parts[0]
                            bb = parts[1]
                            c = parts[2]
                            dflag = parts[3]
                            data_hex = ''.join(parts[4:])

                            # device byte (assume hex)
                            try:
                                device_byte = int(c, 16)
                                # device id: upper 3 bits (bits 7..5)
                                device_id = (device_byte >> 1) & 0b111
                                panic_flag = bool(device_byte & 0x01)
                                parsed['device_id'] = device_id
                                parsed['panic'] = panic_flag
                            except Exception:
                                parsed['device_id'] = None
                                parsed['panic'] = False

                            # parse aa and bb: oxygen and battery (hex -> 0-100 expected)
                            try:
                                parsed['ox'] = max(0, min(100, int(aa, 16)))
                            except Exception:
                                parsed['ox'] = None
                            try:
                                parsed['bat'] = max(0, min(100, int(bb, 16)))
                            except Exception:
                                parsed['bat'] = None

                            # fall flag: '0' or '1'
                            try:
                                parsed['fall'] = (str(dflag).strip() == '1')
                            except Exception:
                                parsed['fall'] = False

                            # parse ADC samples: 16-bit each, represented as 4 hex chars (eeff)
                            try:
                                samples = []
                                # ensure length is multiple of 4; process as many full samples as available up to 1280
                                max_samples = 1280
                                total_chars = len(data_hex)
                                max_chars = min(total_chars, max_samples * 4)
                                for i in range(0, max_chars, 4):
                                    chunk = data_hex[i:i+4]
                                    if len(chunk) < 4:
                                        break
                                    # parse as big-endian 16-bit
                                    val = int(chunk, 16)
                                    samples.append((val*3.3)/4096)
                                if samples:
                                    parsed['adc'] = samples
                            except Exception:
                                parsed['adc'] = None
                    except Exception:
                        # keep parsed as defaults on any parse error
                        pass

                    # push parsed dict to queue if present
                    if self.data_queue is not None:
                        try:
                            self.data_queue.put_nowait(parsed)
                        except Exception:
                            pass

                # handle outgoing: check out_queue and write any pending frames
                if self.out_queue is not None and self.uart is not None and self.uart.is_open:
                    try:
                        # send all pending messages without blocking
                        while True:
                            out_item = self.out_queue.get_nowait()
                            try:
                                if out_item is None:
                                    continue
                                # ensure bytes
                                if isinstance(out_item, str):
                                    out_bytes = out_item.encode('ascii')
                                else:
                                    out_bytes = bytes(out_item)
                                try:
                                    self.uart.write(out_bytes)
                                except Exception:
                                    # write failed, ignore and continue
                                    pass
                            except Exception:
                                # issue with item encoding; continue
                                pass
                    except Exception:
                        # queue empty or other issue; continue
                        pass

                time.sleep(0.05)
        except serial.SerialException as e:
            if self.callback:
                try:
                    self.callback(f" Error UART: {e}")
                except Exception:
                    pass

    def stop(self):
        self.running = False
#--------------------------------------------


class Controlador(ScreenManager):
    def ir_a(self, nombre_pantalla, direccion="right"):
        self.transition = SlideTransition(direction=direccion)
        self.current = nombre_pantalla



class pruebaWidgetsApp(App):
    def build(self):
        Builder.load_file("my.kv")
        return Controlador()


if __name__ == "__main__":
    model = tf.keras.models.load_model('best_model.h5')
    pruebaWidgetsApp().run()

