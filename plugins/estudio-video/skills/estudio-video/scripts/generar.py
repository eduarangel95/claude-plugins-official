#!/usr/bin/env python3
"""Motor neuronal: genera clips con modelos Wan (pesos abiertos, Apache 2.0).

Lo llama estudio.py con un JSON de trabajos. Carga por fases (primero el
codificador de texto, después el transformer) para caber en GPUs modestas.
"""
import argparse
import gc
import json
import subprocess
import sys
from pathlib import Path

GRIS = (128, 128, 128)


def leer_frames(ruta, ancho, alto, fps, maximo, ultimos=False):
    """Decodifica con ffmpeg a imágenes PIL, recortando para llenar el cuadro."""
    from PIL import Image
    # Con una sola imagen el filtro fps puede no emitir nada: ahí se pasa fps=None.
    vf = ((f"fps={fps}," if fps else "") + f"scale={ancho}:{alto}:force_original_aspect_ratio=increase:"
          f"flags=lanczos,crop={ancho}:{alto}")
    limite = [] if ultimos else ["-frames:v", str(maximo)]
    crudo = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(ruta), "-vf", vf, *limite,
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, stdout=subprocess.PIPE).stdout
    n = ancho * alto * 3
    frames = [Image.frombytes("RGB", (ancho, alto), crudo[i:i + n])
              for i in range(0, len(crudo) - n + 1, n)]
    if not frames:
        raise ValueError(f"no se pudo leer ningún fotograma de {ruta}")
    return frames[-maximo:] if ultimos else frames[:maximo]


def imagen(ruta, ancho, alto):
    return leer_frames(ruta, ancho, alto, None, 1)[0]


def leer_mascara(ruta, w, h, fps, n):
    fija = Path(ruta).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
    return [imagen(ruta, w, h)] if fija else leer_frames(ruta, w, h, fps, n)


def condiciones(t):
    """Construye (video, mascara) para VACE. Blanco = generar, negro = conservar."""
    from PIL import Image
    w, h, n, fps = t["width"], t["height"], t["frames"], t["fps"]
    negro, blanco = Image.new("RGB", (w, h), (0, 0, 0)), Image.new("RGB", (w, h), (255, 255, 255))

    if t.get("control"):
        video = leer_frames(t["control"], w, h, fps, n)
        video += [video[-1]] * (n - len(video))
        return video, [blanco] * n

    if t.get("source"):
        video = leer_frames(t["source"], w, h, fps, n)
        video += [video[-1]] * (n - len(video))
        masc = [m.convert("L").point(lambda v: 255 if v > 127 else 0).convert("RGB")
                for m in leer_mascara(t["mask"], w, h, fps, n)]
        masc += [masc[-1]] * (n - len(masc))
        gris = Image.new("RGB", (w, h), GRIS)
        video = [Image.composite(gris, v, m.convert("L")) for v, m in zip(video, masc)]
        return video, masc

    video, masc = [Image.new("RGB", (w, h), GRIS)] * n, [blanco] * n
    if t.get("tail_of"):
        cola = leer_frames(t["tail_of"], w, h, fps, 9, ultimos=True)
        for i, f in enumerate(cola):
            video[i], masc[i] = f, negro
    if t.get("image"):
        video[0], masc[0] = imagen(t["image"], w, h), negro
    if t.get("last_image"):
        video[-1], masc[-1] = imagen(t["last_image"], w, h), negro
    if all(m is blanco for m in masc):
        return None, None
    return video, masc


def escribir_mp4(frames, ruta, fps):
    ancho, alto = frames[0].size
    datos = b"".join(f.convert("RGB").tobytes() for f in frames)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{ancho}x{alto}", "-r", str(fps), "-i", "-", "-c:v", "libx264",
         "-crf", "14", "-pix_fmt", "yuv420p", str(ruta)], input=datos, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("trabajos", type=Path)
    ap.add_argument("resultados", type=Path)
    a = ap.parse_args()
    trabajos = json.loads(a.trabajos.read_text(encoding="utf-8"))

    try:
        import torch
        from diffusers import WanImageToVideoPipeline, WanPipeline, WanVACEPipeline
        from diffusers import AutoencoderKLWan
        from transformers import AutoTokenizer, UMT5EncoderModel
    except ImportError as e:
        sys.exit(f"Falta una dependencia ({e}). Instala: pip install -r scripts/requirements.txt")

    if torch.cuda.is_available():
        disp = "cuda"
        # Una T4 emula bfloat16 (lento): float16 en el transformer es mejor ahí.
        tipo = torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16
    elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        disp, tipo = "mps", torch.float16
    else:
        disp, tipo = "cpu", torch.bfloat16

    def liberar():
        gc.collect()
        if disp == "cuda":
            torch.cuda.empty_cache()

    # Fase 1: texto. Todos los modelos Wan de la tabla comparten codificador (UMT5-XXL).
    base = trabajos[0]["model"]
    print(f"[generar] dispositivo={disp} dtype={tipo}; codificando {len(trabajos)} prompt(s)", flush=True)
    tok = AutoTokenizer.from_pretrained(base, subfolder="tokenizer")
    enc = UMT5EncoderModel.from_pretrained(
        base, subfolder="text_encoder", dtype=torch.bfloat16, low_cpu_mem_usage=True,
        device_map={"": disp})
    texto = WanPipeline.from_pretrained(base, tokenizer=tok, text_encoder=enc, transformer=None,
                                        transformer_2=None, vae=None)
    embeds = {}
    with torch.no_grad():
        for t in trabajos:
            p, q = texto.encode_prompt(t["prompt"], t["negative"], True, device=disp)
            embeds[t["id"]] = (p.cpu(), q.cpu())
    del texto, enc
    liberar()

    # Fase 2: vídeo. En orden, porque un plano puede continuar el anterior.
    resultados, actual, pipe = {}, None, None
    for t in trabajos:
        try:
            clave = (t["model"], t["pipeline"])
            if clave != actual:
                pipe = None
                liberar()
                clase = {"vace": WanVACEPipeline, "i2v": WanImageToVideoPipeline, "t2v": WanPipeline}[t["pipeline"]]
                vae = AutoencoderKLWan.from_pretrained(t["model"], subfolder="vae", dtype=torch.float32)
                pipe = clase.from_pretrained(t["model"], vae=vae, text_encoder=None, tokenizer=None, dtype=tipo)
                pipe.vae.enable_tiling()
                if disp == "cuda" and t.get("offload"):
                    pipe.transformer.enable_group_offload(
                        onload_device=torch.device("cuda"), offload_device=torch.device("cpu"),
                        offload_type="leaf_level", use_stream=True)
                    pipe.vae.to("cuda")
                elif disp == "cuda":
                    pipe.enable_model_cpu_offload()
                else:
                    pipe.to(disp)
                actual = clave
            pos, neg = embeds[t["id"]]
            args = dict(prompt_embeds=pos.to(disp, tipo), negative_prompt_embeds=neg.to(disp, tipo),
                        width=t["width"], height=t["height"], num_frames=t["frames"],
                        num_inference_steps=t["steps"], guidance_scale=t["guidance"],
                        generator=torch.Generator("cpu").manual_seed(t["seed"]), output_type="pil")
            if t["pipeline"] == "vace":
                video, masc = condiciones(t)
                if video:
                    args.update(video=video, mask=masc)
                refs = t.get("references") or []
                if refs:
                    from PIL import Image
                    args["reference_images"] = [Image.open(r).convert("RGB") for r in refs]
                args["conditioning_scale"] = t.get("strength", 1.0)
            elif t["pipeline"] == "i2v":
                args["image"] = imagen(t["image"], t["width"], t["height"])
            print(f"[generar] {t['id']}: {t['width']}x{t['height']} {t['frames']}f", flush=True)
            frames = pipe(**args).frames[0]
            escribir_mp4(frames, t["output"], t["fps"])
            resultados[t["id"]] = {"status": "SUCCEEDED"}
        except Exception as e:  # un plano fallido no detiene a los demás
            resultados[t["id"]] = {"status": "FAILED", "error": f"{type(e).__name__}: {e}"}
            print(f"[generar] {t['id']} FALLÓ: {e}", file=sys.stderr, flush=True)
            liberar()
        a.resultados.write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
