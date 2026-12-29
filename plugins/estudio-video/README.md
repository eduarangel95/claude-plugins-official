# estudio-video

Estudio interno de vídeo con IA, sin suscripción ni créditos. Usa modelos de pesos abiertos (Wan) y ffmpeg. Implementación propia, sin relación con Runway.

```
/plugin install estudio-video --marketplace eduarangel95/claude-plugins-official
```

Después pide, por ejemplo: "Haz un vídeo de 20 segundos sobre mi cafetería con estas fotos".

| necesitas | para |
|---|---|
| ffmpeg y Python 3.10+ | fotos animadas, clips, títulos, subtítulos, montaje y borradores |
| GPU NVIDIA de 8 GB o más y `pip install -r skills/estudio-video/scripts/requirements.txt` | generar vídeo con IA en local |
| cuenta de Google Colab | generar con IA sin GPU propia, sujeto a sus límites |
| `pip install piper-tts` | voz en off |

La primera generación descarga los modelos (decenas de GB).
