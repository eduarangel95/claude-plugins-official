#!/usr/bin/env python3
"""Estudio de vídeo interno. Solo stdlib + ffmpeg (la generación neuronal vive en generar.py).

  estudio.py doctor                          qué puede hacer esta máquina
  estudio.py validar  proyecto.json          comprueba el proyecto
  estudio.py producir proyecto.json          genera, monta y exporta (reanuda si se corta)
  estudio.py producir proyecto.json --borrador   maqueta sin GPU para aprobar ritmo y texto
  estudio.py colab    proyecto.json          paquete para generar en una GPU gratuita
  estudio.py importar proyecto.json resultados.zip
  estudio.py estado   proyecto.json
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent

VACE_LITE = "Wan-AI/Wan2.1-VACE-1.3B-diffusers"
VACE_MAX = "Wan-AI/Wan2.1-VACE-14B-diffusers"
TI2V_5B = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"

RATIOS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5), "21:9": (21, 9)}
# Tamaños de generación (múltiplos de 32) cercanos al presupuesto de píxeles de cada modelo.
GEN_480 = {"16:9": (832, 480), "9:16": (480, 832), "1:1": (624, 624), "4:5": (544, 672), "21:9": (960, 416)}
GEN_720 = {"16:9": (1280, 704), "9:16": (704, 1280), "1:1": (960, 960), "4:5": (832, 1056), "21:9": (1472, 640)}

CAMARA = {  # texto para el modelo; las que tienen recorrido también valen para fotos fijas
    "static": "locked-off static camera",
    "push_in": "slow smooth dolly push-in toward the subject",
    "pull_out": "slow smooth dolly pull-out revealing the surroundings",
    "pan_left": "smooth camera pan to the left",
    "pan_right": "smooth camera pan to the right",
    "tilt_up": "smooth camera tilt upward",
    "tilt_down": "smooth camera tilt downward",
    "drift": "very subtle floating camera drift",
    "orbit": "camera slowly orbits around the subject, parallax in the background",
    "tracking": "camera tracks alongside the moving subject",
    "crane_up": "camera cranes up high above the scene",
    "handheld": "natural handheld camera with subtle shake",
    "fpv": "fast FPV drone shot flying forward through the scene",
}
# (centro_x, centro_y, zoom) inicial y final, en fracción del cuadro
RECORRIDO = {
    "static": ((.5, .5, 1), (.5, .5, 1)),
    "push_in": ((.5, .5, 1), (.5, .5, 1.25)),
    "pull_out": ((.5, .5, 1.25), (.5, .5, 1)),
    "pan_left": ((.6, .5, 1.25), (.4, .5, 1.25)),
    "pan_right": ((.4, .5, 1.25), (.6, .5, 1.25)),
    "tilt_up": ((.5, .6, 1.25), (.5, .4, 1.25)),
    "tilt_down": ((.5, .4, 1.25), (.5, .6, 1.25)),
    "drift": ((.48, .51, 1.06), (.52, .49, 1.1)),
}
LOOKS = {
    "none": "",
    "cine": "eq=contrast=1.08:saturation=0.92,colorbalance=rs=-0.03:bs=0.05:rh=0.05:bh=-0.04,vignette=PI/6",
    "warm": "colorbalance=rm=0.06:bm=-0.05:rh=0.04:bh=-0.03,eq=saturation=1.08",
    "cold": "colorbalance=rm=-0.05:bm=0.07:bs=0.04,eq=contrast=1.05:saturation=0.9",
    "bw": "hue=s=0,eq=contrast=1.18",
    "analog": "curves=all='0/0.05 0.5/0.52 1/0.95',eq=saturation=0.85,noise=alls=9:allf=t,vignette=PI/5",
    "vivid": "eq=contrast=1.1:saturation=1.3",
}
TRANSICIONES = {"cut": None, "fade": "fade", "black": "fadeblack", "white": "fadewhite",
                "wipe": "wipeleft", "slide": "slideleft", "zoom": "zoomin", "dissolve": "dissolve"}
NEGATIVO = ("worst quality, low quality, blurry, jittery, distorted, deformed, extra fingers, "
            "fused fingers, bad anatomy, subtitles, text, watermark, static, overexposed")
CAMPOS_PLANO = {"id", "type", "duration", "prompt", "camera", "first_frame", "last_frame", "continue_from",
                "characters", "source", "mask", "control", "strength", "seed", "transition", "transition_s",
                "narration", "narration_file", "image", "start", "keep_audio", "text", "subtitle",
                "background", "smooth"}
CAMPOS_PROYECTO = {"title", "ratio", "height", "fps", "quality", "look", "style", "negative", "characters",
                   "shots", "audio", "captions", "exports"}


class Fallo(Exception):
    pass


def ejecutar(cmd, cwd=None):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, errors="replace")
    if r.returncode:
        raise Fallo(f"{Path(str(cmd[0])).name} falló:\n" + r.stderr.strip()[-1500:])
    return r.stdout


def ffmpeg(*args, cwd=None):
    ejecutar(["ffmpeg", "-v", "error", "-y", *args], cwd)


def sondear(ruta):
    d = json.loads(ejecutar(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", ruta]))
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    return {"duration": float(d["format"].get("duration", 0) or 0),
            "audio": any(s["codec_type"] == "audio" for s in d["streams"]),
            "size": (v["width"], v["height"]) if v else None}


def par(x):
    return int(round(x / 2)) * 2


def dimensiones(ratio, corto):
    a, b = RATIOS[ratio]
    return (par(corto * a / b), par(corto)) if a >= b else (par(corto), par(corto * b / a))


# ---------------------------------------------------------------- proyecto

class Proyecto:
    def __init__(self, ruta):
        self.ruta = Path(ruta).resolve()
        self.dir = self.ruta.parent
        try:
            self.d = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise Fallo(f"No puedo leer {ruta}: {e}")
        if not isinstance(self.d, dict):
            raise Fallo("El proyecto debe ser un objeto JSON.")
        self.trabajo = self.dir / (self.ruta.stem + "_trabajo")
        self.salida = self.dir / (self.ruta.stem + "_salida")
        d = self.d
        self.ratio = d.get("ratio", "16:9")
        self.alto = d.get("height", 1080)
        self.fps = d.get("fps", 24)
        self.planos = d.get("shots") or []
        self.audio = d.get("audio") or {}
        self.pers = d.get("characters") or {}

    def archivo(self, valor):
        return (self.dir / valor).resolve()

    def por_id(self, i):
        return next((s for s in self.planos if s.get("id") == i), None)

    def archivos_de(self, s):
        """(etiqueta, ruta relativa) de cada archivo de entrada del plano."""
        for k in ("image", "first_frame", "last_frame", "source", "mask", "control", "background", "narration_file"):
            if s.get(k):
                yield k, s[k]
        for c in s.get("characters", []):
            for i, img in enumerate((self.pers.get(c) or {}).get("images", [])):
                yield f"characters.{c}.{i}", img

    def validar(self):
        e, d = [], self.d
        e += [f"campo desconocido en el proyecto: {k}" for k in d if k not in CAMPOS_PROYECTO]
        for r in [self.ratio, *d.get("exports", [])]:
            if r not in RATIOS:
                e.append(f"proporción no válida: {r} (usa {', '.join(RATIOS)})")
        if not isinstance(self.alto, int) or not 240 <= self.alto <= 2160:
            e.append("height (lado corto en píxeles) debe ser un entero entre 240 y 2160")
        if self.fps not in (24, 25, 30, 50, 60):
            e.append("fps debe ser 24, 25, 30, 50 o 60")
        if d.get("look", "none") not in LOOKS:
            e.append(f"look no válido (usa {', '.join(LOOKS)})")
        if d.get("quality", "auto") not in ("auto", "lite", "standard", "max"):
            e.append("quality debe ser auto, lite, standard o max")
        if self.audio.get("music") and not self.archivo(self.audio["music"]).is_file():
            e.append(f"no existe audio.music: {self.audio['music']}")
        if not self.planos:
            e.append("shots está vacío")
        vistos, previo = set(), None
        for n, s in enumerate(self.planos, 1):
            i, tipo, dur = s.get("id"), s.get("type"), s.get("duration")
            p = f"plano {i or n}: "
            if not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", i):
                e.append(p + "id debe tener solo letras, números, _ o -")
            elif i in vistos:
                e.append(p + "id repetido")
            e += [p + f"campo desconocido: {k}" for k in s if k not in CAMPOS_PLANO]
            ok_dur = isinstance(dur, (int, float)) and not isinstance(dur, bool) and .5 <= dur <= 120
            if not ok_dur:
                e.append(p + "duration debe estar entre 0.5 y 120 segundos")
            for k, f in self.archivos_de(s):
                if not self.archivo(f).is_file():
                    e.append(p + f"no existe {k}: {f}")
            for c in s.get("characters", []):
                if c not in self.pers:
                    e.append(p + f"personaje sin definir: {c}")
            tr = s.get("transition", "cut")
            if tr not in TRANSICIONES:
                e.append(p + f"transición no válida: {tr} (usa {', '.join(TRANSICIONES)})")
            elif tr != "cut" and ok_dur and previo and previo.get("duration"):
                t = s.get("transition_s", .5)
                if not 0 < t < min(dur, previo["duration"]) / 2:
                    e.append(p + "transition_s debe ser menor que la mitad de los dos planos que une")
            cam = s.get("camera", "static")
            if tipo == "generate":
                if not s.get("prompt"):
                    e.append(p + "falta prompt")
                if ok_dur and dur > 5:
                    e.append(p + "un plano generado dura como máximo 5 s; divídelo y usa continue_from")
                if cam not in CAMARA:
                    e.append(p + f"cámara no válida: {cam} (usa {', '.join(CAMARA)})")
                c = s.get("continue_from")
                if c and (c not in vistos or self.por_id(c).get("type") != "generate"):
                    e.append(p + "continue_from debe apuntar a un plano generate anterior")
                if s.get("source") and not s.get("mask"):
                    e.append(p + "source necesita mask (blanco = zona a regenerar); para rehacer todo el plano usa control")
                if s.get("mask") and not s.get("source"):
                    e.append(p + "mask necesita source")
                modos = [k for k in ("source", "control") if s.get(k)]
                if len(modos) > 1 or (modos and any(s.get(k) for k in ("first_frame", "last_frame", "continue_from"))):
                    e.append(p + "source, control y los fotogramas clave/continue_from no se combinan")
                if c and s.get("first_frame"):
                    e.append(p + "usa first_frame o continue_from, no los dos")
            elif tipo == "still":
                if not s.get("image"):
                    e.append(p + "falta image")
                if cam not in RECORRIDO:
                    e.append(p + f"cámara no válida para foto fija: {cam} (usa {', '.join(RECORRIDO)})")
            elif tipo == "clip":
                if not s.get("source"):
                    e.append(p + "falta source")
            elif tipo == "title":
                if not s.get("text"):
                    e.append(p + "falta text")
            else:
                e.append(p + "type debe ser generate, still, clip o title")
            if isinstance(i, str):
                vistos.add(i)
            previo = s
        if e:
            raise Fallo("El proyecto tiene errores:\n  - " + "\n  - ".join(e))

    # -- estado reanudable
    def estado(self):
        f = self.trabajo / "estado.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}

    def guardar_estado(self, e):
        self.trabajo.mkdir(exist_ok=True)
        tmp = self.trabajo / "estado.tmp"
        tmp.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.trabajo / "estado.json")

    def huella(self, s):
        """Cambia solo si cambia algo que afecta al clip (contenido de archivos, no rutas)."""
        claves = ("prompt", "duration", "camera", "seed", "strength", "characters")
        datos = {k: s.get(k) for k in claves}
        datos["g"] = [self.d.get(k) for k in ("quality", "style", "negative")] + [self.ratio]
        datos["p"] = [(self.pers.get(c) or {}).get("description") for c in s.get("characters", [])]
        datos["f"] = [(k, hashlib.sha256(self.archivo(f).read_bytes()).hexdigest())
                      for k, f in self.archivos_de(s) if k != "narration_file"]
        if s.get("continue_from"):
            datos["c"] = self.huella(self.por_id(s["continue_from"]))
        return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()[:20]

    def clip(self, s):
        return self.trabajo / "clips" / f"{s['id']}.mp4"

    def listo(self, s, estado):
        r = estado.get(s["id"], {})
        return r.get("status") == "SUCCEEDED" and r.get("huella") == self.huella(s) and self.clip(s).is_file()

    def pendientes(self):
        e = self.estado()
        return [s for s in self.planos if s["type"] == "generate" and not self.listo(s, e)]


# ---------------------------------------------------------------- generación

def vram_gb():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=15)
        return max(int(x) for x in r.stdout.split()) / 1024 if r.returncode == 0 and r.stdout.strip() else 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def nivel(pedido, vram):
    if pedido != "auto":
        return pedido
    return "standard" if vram >= 22 else "lite"


def trabajo_de(p, s, niv):
    simple = not any(s.get(k) for k in ("last_frame", "continue_from", "source", "control")) and \
        not any((p.pers.get(c) or {}).get("images") for c in s.get("characters", []))
    if niv == "standard" and simple:
        modelo, tuberia, fps, dims, pasos = TI2V_5B, "i2v" if s.get("first_frame") else "t2v", 24, GEN_720, 40
    else:
        modelo, tuberia, fps, pasos = (VACE_MAX if niv == "max" else VACE_LITE), "vace", 16, 30
        dims = GEN_480
    w, h = dims[p.ratio]
    frames = 4 * math.ceil(s["duration"] * fps / 4) + 1
    desc = [p.pers[c]["description"] for c in s.get("characters", []) if p.pers[c].get("description")]
    cam = s.get("camera")
    partes = [s["prompt"], *desc, CAMARA[cam] if cam else "", p.d.get("style", "")]
    t = {"id": s["id"], "model": modelo, "pipeline": tuberia, "width": w, "height": h, "fps": fps,
         "frames": frames, "steps": pasos, "guidance": 5.0, "seed": s.get("seed", 42),
         "strength": s.get("strength", 1.0), "offload": niv == "max",
         "prompt": ". ".join(x.strip().rstrip(".") for x in partes if x and x.strip()),
         "negative": p.d.get("negative", NEGATIVO), "output": str(p.clip(s))}
    for campo, destino in (("first_frame", "image"), ("last_frame", "last_image"), ("source", "source"),
                           ("mask", "mask"), ("control", "control")):
        if s.get(campo):
            t[destino] = str(p.archivo(s[campo]))
    if s.get("continue_from"):
        t["tail_of"] = str(p.clip(p.por_id(s["continue_from"])))
    t["references"] = [str(p.archivo(i)) for c in s.get("characters", []) for i in p.pers[c].get("images", [])]
    return t


def generar(p, permitir_cpu=False):
    pend = p.pendientes()
    if not pend:
        return
    vram = vram_gb()
    if vram < 7.5 and not permitir_cpu:
        raise Fallo(
            f"{len(pend)} plano(s) necesitan una GPU NVIDIA con 8 GB o más y aquí no hay: "
            + ", ".join(s["id"] for s in pend) + "\n"
            "  - maqueta ahora:       estudio.py producir proyecto.json --borrador\n"
            "  - GPU gratuita:        estudio.py colab proyecto.json\n"
            "  - sin IA:              cambia esos planos a still, clip o title\n"
            "  - CPU (muy lento):     añade --cpu")
    niv = nivel(p.d.get("quality", "auto"), vram)
    (p.trabajo / "clips").mkdir(parents=True, exist_ok=True)
    trabajos, est = [trabajo_de(p, s, niv) for s in pend], p.estado()
    for s in pend:
        est[s["id"]] = {"status": "RUNNING", "huella": p.huella(s)}
    p.guardar_estado(est)
    ft, fr = p.trabajo / "trabajos.json", p.trabajo / "resultados.json"
    ft.write_text(json.dumps(trabajos, ensure_ascii=False, indent=1), encoding="utf-8")
    fr.unlink(missing_ok=True)
    print(f"Generando {len(pend)} plano(s), nivel {niv}")
    codigo = subprocess.run([sys.executable, AQUI / "generar.py", ft, fr]).returncode
    res = json.loads(fr.read_text(encoding="utf-8")) if fr.is_file() else {}
    fallos = []
    for s, t in zip(pend, trabajos):
        r = res.get(s["id"], {"status": "FAILED", "error": f"el motor terminó antes (código {codigo})"})
        est[s["id"]] = {"huella": p.huella(s), "model": t["model"], "seed": t["seed"], **r}
        if r["status"] != "SUCCEEDED":
            fallos.append(f"{s['id']}: {r.get('error')}")
    p.guardar_estado(est)
    if fallos:
        raise Fallo("Planos fallidos (los demás quedan guardados):\n  - " + "\n  - ".join(fallos))


# ---------------------------------------------------------------- render por plano

def camara_foto(nombre, w, h, n):
    """Movimiento subpíxel con perspective sobre un lienzo 2x: sin el temblor de zoompan."""
    (x0, y0, z0), (x1, y1, z1) = RECORRIDO[nombre]
    q = f"(in/{max(n - 1, 1)})"
    s = f"({q}*{q}*(3-2*{q}))"
    z = f"({z0}+({z1 - z0:.4f})*{s})"
    cx, cy = f"({x0}+({x1 - x0:.4f})*{s})", f"({y0}+({y1 - y0:.4f})*{s})"
    izq, der = f"W*({cx}-0.5/{z})", f"W*({cx}+0.5/{z})"
    sup, inf = f"H*({cy}-0.5/{z})", f"H*({cy}+0.5/{z})"
    return (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase:flags=lanczos,crop={w * 2}:{h * 2},"
            f"perspective=x0='{izq}':y0='{sup}':x1='{der}':y1='{sup}':x2='{izq}':y2='{inf}':x3='{der}':y3='{inf}'"
            f":interpolation=cubic:sense=source:eval=frame,scale={w}:{h}:flags=lanczos")


def llenar(w, h):
    return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}"


def texto_capas(dirw, base, bloques, w):
    """Una capa drawtext por línea; el texto va en archivo para no escapar nada."""
    filtros, lineas = [], []
    for txt, tam, color in bloques:
        for l in txt.split("\n"):
            for x in textwrap.wrap(l, max(6, int(w * .84 / (tam * .56)))) or [""]:
                lineas.append((x, tam, color))
    total = sum(t * 1.25 for _, t, _ in lineas)
    y = 0
    for k, (l, tam, color) in enumerate(lineas):
        f = f"{base}_{k}.txt"
        (dirw / f).write_text(l, encoding="utf-8")
        filtros.append(f"drawtext=textfile={f}:expansion=none:font=Sans:fontsize={tam}:fontcolor={color}:"
                       f"x=(w-text_w)/2:y=(h-{total:.0f})/2+{y:.0f}:alpha='min(1,t/0.4)'")
        y += tam * 1.25
    return ",".join(filtros)


def render_plano(p, s, w, h, dirw, borrador):
    fps, dur = p.fps, s["duration"]
    n = round(dur * fps)
    sal, tipo = dirw / f"{s['id']}.mp4", s["type"]
    foto = None
    if tipo == "still":
        foto = p.archivo(s["image"])
    esbozo = tipo == "generate" and borrador and not p.listo(s, p.estado())
    if esbozo and s.get("first_frame"):
        foto = p.archivo(s["first_frame"])
    m = min(w, h)
    if foto:
        cam = s.get("camera", "drift")
        ent = ["-loop", "1", "-framerate", fps, "-i", foto]
        vf = camara_foto(cam if cam in RECORRIDO else "drift", w, h, n)
    elif tipo == "clip" or (tipo == "generate" and not esbozo):
        origen = p.archivo(s["source"]) if tipo == "clip" else p.clip(s)
        ini = s.get("start", 0) if tipo == "clip" else 0
        queda = sondear(origen)["duration"] - ini
        if tipo == "clip" and queda < dur - .1:
            raise Fallo(f"plano {s['id']}: pide {dur} s pero al clip le quedan {max(queda, 0):.2f} s desde start={ini}")
        ent = ["-ss", ini, "-i", origen]
        # Los modelos VACE salen a 16 fps: interpolar evita el tirón al pasar a 24/30.
        suave = s.get("smooth", tipo == "generate")
        vf = f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:vsbmc=1," if suave else f"fps={fps},"
        vf += llenar(w, h) + ",tpad=stop_mode=clone:stop_duration=2"
    else:
        fondo = s.get("background") if tipo == "title" else None
        ent = ["-loop", "1", "-framerate", fps, "-i", p.archivo(fondo)] if fondo else \
            ["-f", "lavfi", "-i", f"color=c=0x101418:s={w}x{h}:r={fps}"]
        vf = llenar(w, h) + (",eq=brightness=-0.25" if fondo else "")
        if tipo == "title":
            bl = [(s["text"], par(m * .1), "white")]
            if s.get("subtitle"):
                bl.append((s["subtitle"], par(m * .045), "0xC8D0D8"))
        else:
            bl = [(f"{s['id']} · {s.get('camera', 'static')} · {dur} s", par(m * .035), "0x7FB3FF"),
                  (s["prompt"], par(m * .045), "white")]
        vf += "," + texto_capas(dirw, s["id"], bl, w)
    look = LOOKS[p.d.get("look", "none")]
    if look and not esbozo:
        vf += "," + look
    if esbozo:
        (dirw / "borrador.txt").write_text("BORRADOR", encoding="utf-8")
        vf += f",drawtext=textfile=borrador.txt:font=Sans:fontsize={par(m * .04)}:fontcolor=yellow:x=20:y=20"
    ffmpeg(*ent, "-vf", vf + ",setsar=1,format=yuv420p", "-frames:v", n, "-r", fps, "-an",
           "-c:v", "libx264", "-crf", 14, "-preset", "veryfast", sal, cwd=dirw)
    return sal


# ---------------------------------------------------------------- audio y subtítulos

def narraciones(p):
    """Devuelve {id: wav}. Voz local con Piper, o archivos grabados por el usuario."""
    res, d = {}, p.trabajo / "voz"
    for s in p.planos:
        if s.get("narration_file"):
            res[s["id"]] = p.archivo(s["narration_file"])
        elif s.get("narration") and p.audio.get("voice"):
            d.mkdir(parents=True, exist_ok=True)
            voz = p.audio["voice"]
            marca = hashlib.sha256((voz + "\0" + s["narration"]).encode()).hexdigest()[:12]
            f = d / f"{s['id']}_{marca}.wav"
            if not f.is_file():
                voces = Path(os.environ.get("ESTUDIO_VOCES", Path.home() / ".cache/estudio-video/voces"))
                voces.mkdir(parents=True, exist_ok=True)
                if not (voces / f"{voz}.onnx").is_file():
                    ejecutar([sys.executable, "-m", "piper.download_voices", "--data-dir", voces, voz])
                tmp, txt = f.with_suffix(".tmp.wav"), f.with_suffix(".txt")
                txt.write_text(" ".join(s["narration"].split()), encoding="utf-8")
                ejecutar([sys.executable, "-m", "piper", "-m", voz, "--data-dir", voces, "-i", txt, "-f", tmp])
                os.replace(tmp, f)
            res[s["id"]] = f
    largos = []
    for i, f in res.items():
        dv, dp = sondear(f)["duration"], p.por_id(i)["duration"]
        if dv > dp + .05:
            largos.append(f"{i}: la voz dura {dv:.1f} s y el plano {dp} s")
    if largos:
        raise Fallo("Alarga el plano o acorta el texto:\n  - " + "\n  - ".join(largos))
    return res


def inicios(planos):
    t, r = 0.0, {}
    for k, s in enumerate(planos):
        if k and s.get("transition", "cut") != "cut":
            t -= s.get("transition_s", .5)
        r[s["id"]] = t
        t += s["duration"]
    return r, t


def cortes_subtitulo(texto, ini, dur, ancho):
    texto = " ".join(texto.split())
    trozos = textwrap.wrap(texto, ancho)
    # Estrecha el ancho mientras no aparezcan más cortes: evita una palabra suelta al final.
    while ancho > 12 and len(textwrap.wrap(texto, ancho - 1)) == len(trozos):
        ancho -= 1
        trozos = textwrap.wrap(texto, ancho)
    total, t = sum(len(x) for x in trozos) or 1, ini
    for x in trozos:
        fin = t + dur * len(x) / total
        yield t, fin, x
        t = fin


def reloj(t, sep, dec):
    u = round(t * 10 ** dec)
    seg, frac = divmod(u, 10 ** dec)
    return f"{seg // 3600:0{2 if dec == 3 else 1}d}:{seg // 60 % 60:02d}:{seg % 60:02d}{sep}{frac:0{dec}d}"


def subtitulos(p, voces, tiempos, w, h, dirw):
    filas = []
    for s in p.planos:
        if s.get("narration"):
            dur = sondear(voces[s["id"]])["duration"] if s["id"] in voces else s["duration"]
            filas += cortes_subtitulo(s["narration"], tiempos[s["id"]], dur, 28 if h > w else 42)
    if not filas:
        return None
    m = min(w, h)
    ass = ("[Script Info]\nScriptType: v4.00+\n" f"PlayResX: {w}\nPlayResY: {h}\n\n[V4+ Styles]\n"
           "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, "
           "Shadow, Alignment, MarginL, MarginR, MarginV\n"
           f"Style: D,Sans,{round(m * .055)},&H00FFFFFF,&H00000000,&H80000000,-1,1,{max(2, round(m * .004))},1,2,"
           f"{round(w * .07)},{round(w * .07)},{round(h * (.2 if h > w else .07))}\n\n[Events]\n"
           "Format: Layer, Start, End, Style, Text\n")
    srt = ""
    for k, (a, b, x) in enumerate(filas, 1):
        limpio = x.replace("\\", "/").replace("{", "(").replace("}", ")")
        ass += f"Dialogue: 0,{reloj(a, '.', 2)},{reloj(b, '.', 2)},D,{limpio}\n"
        srt += f"{k}\n{reloj(a, ',', 3)} --> {reloj(b, ',', 3)}\n{x}\n\n"
    (dirw / "subs.ass").write_text(ass, encoding="utf-8")
    return srt


def mezcla(p, voces, tiempos, total, dirw):
    """Voz + audio original + música atenuada bajo la voz, normalizado a -14 LUFS."""
    ent, fil, voz, amb = [], [], [], []

    def pista(ruta, ini, filtro, lista, antes=()):
        k = sum(1 for x in ent if x == "-i")
        ent.extend([*antes, "-i", ruta])
        ms = max(0, round(ini * 1000))
        fil.append(f"[{k}:a]{filtro}aresample=48000,aformat=channel_layouts=stereo,adelay={ms}:all=1[a{k}]")
        lista.append(f"[a{k}]")

    for s in p.planos:
        if s["id"] in voces:
            pista(voces[s["id"]], tiempos[s["id"]], "", voz)
        if s["type"] == "clip" and s.get("keep_audio") and sondear(p.archivo(s["source"]))["audio"]:
            pista(p.archivo(s["source"]), tiempos[s["id"]], f"atrim=0:{s['duration']},asetpts=PTS-STARTPTS,", voz,
                  ["-ss", s.get("start", 0)])
    if p.audio.get("music"):
        db = p.audio.get("music_db", -16)
        pista(p.archivo(p.audio["music"]), 0,
              f"atrim=0:{total},volume={db}dB,afade=t=out:st={max(0, total - 1.5)}:d=1.5,", amb, ["-stream_loop", "-1"])
    if not voz and not amb:
        return None
    if voz:
        fil.append(f"{''.join(voz)}amix=inputs={len(voz)}:normalize=0:duration=longest,apad,atrim=0:{total}[v]")
    if voz and amb:
        fil.append("[v]asplit[v1][v2]")
        fil.append(f"{amb[0]}[v2]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[m]")
        fil.append("[v1][m]amix=inputs=2:normalize=0:duration=longest[x]")
    fin = "[x]" if voz and amb else "[v]" if voz else amb[0]
    fil.append(f"{fin}loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,apad,atrim=0:{total}[o]")
    ffmpeg(*ent, "-filter_complex", ";".join(fil), "-map", "[o]", dirw / "mezcla.wav")
    return dirw / "mezcla.wav"


# ---------------------------------------------------------------- montaje

def montar(p, ratio, voces, borrador):
    w, h = dimensiones(ratio, min(p.alto, 480) if borrador else p.alto)
    nombre = ratio.replace(":", "x")
    dirw = p.trabajo / ("borrador" if borrador else "render") / nombre
    shutil.rmtree(dirw, ignore_errors=True)
    dirw.mkdir(parents=True)
    p.salida.mkdir(exist_ok=True)
    clips = [render_plano(p, s, w, h, dirw, borrador) for s in p.planos]
    tiempos, total = inicios(p.planos)

    ent = [x for c in clips for x in ("-i", c)]
    fil = [f"[{k}:v]settb=AVTB,setpts=PTS-STARTPTS[c{k}]" for k in range(len(clips))]
    act = "[c0]"
    for k, s in enumerate(p.planos[1:], 1):
        tr = TRANSICIONES[s.get("transition", "cut")]
        if tr:
            paso = f"xfade=transition={tr}:duration={s.get('transition_s', .5)}:offset={tiempos[s['id']]:.4f}"
        else:
            paso = "concat=n=2:v=1:a=0"
        fil.append(f"{act}[c{k}]{paso},fps={p.fps},settb=AVTB[j{k}]")
        act = f"[j{k}]"
    srt = subtitulos(p, voces, tiempos, w, h, dirw)
    quemar = srt and p.d.get("captions", True)
    fil.append(f"{act}{'ass=subs.ass,' if quemar else ''}format=yuv420p[vf]")
    audio = mezcla(p, voces, tiempos, total, dirw)
    ea, ma = [], []
    if audio:
        ea = ["-i", audio]
        ma = ["-map", f"{len(clips)}:a", "-c:a", "aac", "-b:a", "192k"]
    base = f"{p.ruta.stem}_{nombre}" + ("_borrador" if borrador else "")
    final = p.salida / f"{base}.mp4"
    ffmpeg(*ent, *ea, "-filter_complex", ";".join(fil), "-map", "[vf]", *ma, "-t", f"{total:.4f}",
           "-c:v", "libx264", "-crf", 18, "-preset", "medium", "-movflags", "+faststart", final, cwd=dirw)
    if srt:
        (p.salida / f"{base}.srt").write_text(srt, encoding="utf-8")

    # Control de calidad: medidas y hoja de contactos (un fotograma del centro de cada plano).
    inf = sondear(final)
    avisos = []
    if abs(inf["duration"] - total) > .15:
        avisos.append(f"dura {inf['duration']:.2f} s, se esperaban {total:.2f}")
    if inf["size"] != (w, h):
        avisos.append(f"tamaño {inf['size']}, se esperaba {(w, h)}")
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", final, "-vf", "blackdetect=d=1:pic_th=0.98:pix_th=0.03", "-an", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace")
    avisos += [f"negro de {a} a {b} s" for a, b in re.findall(r"black_start:(\S+) black_end:(\S+)", r.stderr)]
    capturas = []
    for k, s in enumerate(p.planos):
        c = dirw / f"hoja_{k:03d}.png"
        ffmpeg("-ss", f"{tiempos[s['id']] + s['duration'] / 2:.3f}", "-i", final, "-frames:v", 1,
               "-vf", "scale=-2:270", c)
        capturas.append(c)
    col = min(4, len(capturas))
    ffmpeg("-framerate", 1, "-i", dirw / "hoja_%03d.png", "-vf",
           f"tile={col}x{math.ceil(len(capturas) / col)}:padding=6", "-frames:v", 1, p.salida / f"{base}_hoja.png")
    print(f"OK  {final}  {w}x{h}  {inf['duration']:.2f} s" + (f"  AVISOS: {'; '.join(avisos)}" if avisos else ""))


def producir(p, a):
    p.trabajo.mkdir(exist_ok=True)
    if not a.borrador:
        generar(p, a.cpu)
    if a.solo_generar:
        return
    voces = narraciones(p)
    for r in dict.fromkeys([p.ratio, *p.d.get("exports", [])]):
        montar(p, r, voces, a.borrador)


# ---------------------------------------------------------------- GPU gratuita

def colab(p):
    pend = p.pendientes()
    if not pend:
        raise Fallo("No hay planos generate pendientes.")
    # Un plano que continúa otro necesita también el original en el paquete.
    ids = {s["id"] for s in pend}
    for s in reversed(p.planos):
        if s["id"] in ids and s.get("continue_from"):
            ids.add(s["continue_from"])
    q = json.loads(json.dumps(p.d))
    q["shots"] = [s for s in q["shots"] if s["id"] in ids]
    q.pop("audio", None)
    for s in q["shots"]:
        for k in ("narration", "narration_file", "transition", "transition_s"):
            s.pop(k, None)
    p.salida.mkdir(exist_ok=True)
    dest = p.salida / "paquete_colab.zip"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        puestos = set()

        def meter(f):
            ruta = p.archivo(f)
            n = f"assets/{hashlib.sha256(ruta.read_bytes()).hexdigest()[:12]}{ruta.suffix.lower()}"
            if n not in puestos:
                z.write(ruta, n)
                puestos.add(n)
            return n

        for s in q["shots"]:
            for k in ("image", "first_frame", "last_frame", "source", "mask", "control", "background"):
                if s.get(k):
                    s[k] = meter(s[k])
        usados = {c for s in q["shots"] for c in s.get("characters", [])}
        q["characters"] = {c: v for c, v in (q.get("characters") or {}).items() if c in usados}
        for v in q["characters"].values():
            v["images"] = [meter(i) for i in v.get("images", [])]
        z.writestr("proyecto.json", json.dumps(q, ensure_ascii=False, indent=1))
        for f in ("estudio.py", "generar.py", "requirements.txt"):
            z.write(AQUI / f, f)
        est = p.estado()
        hechos = {s["id"]: est[s["id"]] for s in p.planos if s["id"] in ids and s["type"] == "generate" and p.listo(s, est)}
        for i in hechos:
            z.write(p.clip(p.por_id(i)), f"proyecto_trabajo/clips/{i}.mp4")
        z.writestr("proyecto_trabajo/estado.json", json.dumps(hechos))
    shutil.copy(AQUI.parent / "assets" / "generar_en_colab.ipynb", p.salida)
    print(f"Paquete: {dest}\nCuaderno: {p.salida / 'generar_en_colab.ipynb'}\n"
          "Ábrelo en Colab con entorno GPU, ejecuta las celdas, sube el paquete y descarga resultados.zip.\n"
          "Después: estudio.py importar proyecto.json resultados.zip")


def importar(p, ruta):
    est, nuevos, viejos = p.estado(), [], []
    (p.trabajo / "clips").mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(ruta) as z:
            nombres = set(z.namelist())
            if "estado.json" not in nombres:
                raise Fallo("resultados.zip no contiene estado.json")
            remoto = json.loads(z.read("estado.json"))
            for s in p.planos:  # solo se extraen nombres esperados
                r, n = remoto.get(s["id"], {}), f"clips/{s['id']}.mp4"
                if s["type"] != "generate" or r.get("status") != "SUCCEEDED" or n not in nombres:
                    continue
                if r.get("huella") != p.huella(s):
                    viejos.append(s["id"])
                    continue
                with z.open(n) as a, open(p.clip(s), "wb") as b:
                    shutil.copyfileobj(a, b)
                est[s["id"]] = {k: r[k] for k in ("status", "huella", "model", "seed") if k in r}
                nuevos.append(s["id"])
    except (OSError, zipfile.BadZipFile) as e:
        raise Fallo(f"No puedo abrir {ruta}: {e}")
    p.guardar_estado(est)
    print(f"Importados: {', '.join(nuevos) or 'ninguno'}")
    if viejos:
        print(f"Ignorados porque el plano cambió después de crear el paquete: {', '.join(viejos)}")
    print(f"Pendientes: {', '.join(s['id'] for s in p.pendientes()) or 'ninguno'}")


def doctor():
    ok = True
    for x in ("ffmpeg", "ffprobe"):
        r = shutil.which(x)
        ok &= bool(r)
        print(f"{x:9} {r or 'FALTA (instala ffmpeg)'}")
    if shutil.which("ffmpeg"):
        filtros = set(re.findall(r"^\s*\S+\s+(\w+)\s", ejecutar(["ffmpeg", "-hide_banner", "-filters"]), re.M))
        faltan = {"drawtext", "ass", "xfade", "perspective", "minterpolate", "loudnorm"} - filtros
        ok &= not faltan
        if faltan:
            print("filtros   FALTAN: " + ", ".join(sorted(faltan)) + " (usa una compilación completa de ffmpeg)")
    v = vram_gb()
    if v >= 7.5:
        print(f"GPU       {v:.0f} GB, nivel {nivel('auto', v)}")
    else:
        print("GPU       sin NVIDIA de 8 GB: usa --borrador, still/clip/title o el paquete Colab")
    from importlib.util import find_spec
    for m, para in (("torch", "generar con IA"), ("diffusers", "generar con IA"), ("piper", "voz en off")):
        print(f"{m:9} {'instalado' if find_spec(m) else 'no instalado (solo para ' + para + ')'}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="orden", required=True)
    sub.add_parser("doctor")
    for n in ("validar", "producir", "colab", "importar", "estado"):
        s = sub.add_parser(n)
        s.add_argument("proyecto")
        if n == "producir":
            s.add_argument("--borrador", action="store_true", help="maqueta a 480p sin GPU")
            s.add_argument("--solo-generar", action="store_true")
            s.add_argument("--cpu", action="store_true", help="permitir generación en CPU")
        if n == "importar":
            s.add_argument("zip")
    a = ap.parse_args()
    try:
        if a.orden == "doctor":
            return doctor()
        p = Proyecto(a.proyecto)
        p.validar()
        if a.orden == "validar":
            print(f"Válido: {len(p.planos)} planos, {inicios(p.planos)[1]:.2f} s")
        elif a.orden == "producir":
            producir(p, a)
        elif a.orden == "colab":
            colab(p)
        elif a.orden == "importar":
            importar(p, a.zip)
        else:
            e = p.estado()
            for s in p.planos:
                r = e.get(s["id"], {})
                if s["type"] == "generate":
                    print(f"{s['id']:20} {'SUCCEEDED' if p.listo(s, e) else 'FAILED' if r.get('status') == 'FAILED' else 'PENDING'}  {r.get('error', '')}")
                else:
                    print(f"{s['id']:20} {s['type']} (no necesita generación)")
        return 0
    except Fallo as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
