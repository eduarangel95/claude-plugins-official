# Formato de proyecto.json

```json
{
  "title": "El faro",
  "ratio": "16:9",
  "height": 1080,
  "fps": 24,
  "quality": "auto",
  "look": "cine",
  "style": "35mm film, soft morning light, muted teal palette",
  "characters": {
    "marina": {
      "description": "Marina, a woman in her 40s with short grey hair and a yellow raincoat",
      "images": ["ref/marina.png"]
    }
  },
  "audio": {"voice": "es_MX-claude-high", "music": "musica.mp3", "music_db": -16},
  "captions": true,
  "exports": ["9:16"],
  "shots": [
    {"id": "titulo", "type": "title", "duration": 2.5, "text": "El faro", "subtitle": "Una historia corta"},
    {"id": "muelle", "type": "generate", "duration": 4, "characters": ["marina"], "camera": "tracking",
     "prompt": "She walks along a wet wooden pier in thick fog, holding a lantern",
     "transition": "fade", "narration": "Marina volvía cada invierno."},
    {"id": "muelle2", "type": "generate", "duration": 3, "characters": ["marina"], "continue_from": "muelle",
     "prompt": "She stops and raises the lantern toward the sea"},
    {"id": "foto", "type": "still", "duration": 3, "image": "faro.jpg", "camera": "push_in", "transition": "dissolve"}
  ]
}
```

Los campos desconocidos dan error, para detectar erratas.

## Proyecto

| campo | valores | por defecto |
|---|---|---|
| `ratio`, `exports` | `16:9` `9:16` `1:1` `4:5` `21:9`. Cada exportación se monta de nuevo: títulos y subtítulos se recolocan | `16:9` |
| `height` | lado corto en píxeles, 240–2160 | 1080 |
| `fps` | 24, 25, 30, 50, 60 | 24 |
| `quality` | `auto`, `lite` (≥8 GB), `standard` (≥24 GB), `max` (14B, muy lento) | `auto` |
| `look` | `none` `cine` `warm` `cold` `bw` `analog` `vivid` | `none` |
| `style`, `negative` | texto añadido a todos los prompts / lo que se quiere evitar | |
| `captions` | quema los subtítulos de `narration`. El `.srt` se crea siempre | `true` |
| `audio.voice` | voz de Piper; se descarga la primera vez. Requiere `pip install piper-tts` | sin voz |
| `audio.music`, `music_db` | archivo del usuario; se repite, y baja sola bajo la voz | −16 |

## Todos los planos

`id`, `type`, `duration` (s), `transition` (`cut` `fade` `black` `white` `wipe` `slide` `zoom` `dissolve`), `transition_s` (0.5; solapa los dos planos y acorta el total), `narration` (texto) y `narration_file` (voz ya grabada; si también hay `narration`, sirve de subtítulo).

## Por tipo

- **title**: `text`, `subtitle`, `background` (imagen).
- **still**: `image`, `camera` (`static` `push_in` `pull_out` `pan_left` `pan_right` `tilt_up` `tilt_down` `drift`).
- **clip**: `source`, `start`, `keep_audio`, `smooth` (interpola fotogramas).
- **generate** (máximo 5 s): `prompt`, `camera` (las anteriores más `orbit` `tracking` `crane_up` `handheld` `fpv`), `seed`, `characters` y un modo:

| modo | campos |
|---|---|
| texto a vídeo | solo `prompt` |
| imagen a vídeo | `first_frame` |
| fotogramas clave | `first_frame` + `last_frame` |
| extender | `continue_from`: id de un plano `generate` anterior; usa sus últimos 9 fotogramas |
| cambiar una zona | `source` + `mask` (imagen o vídeo; blanco = regenerar) |
| guiar por estructura | `control`: vídeo de profundidad, pose, contornos o grises; `strength` 0–1 |

Para un vídeo de grises o de contornos:

```bash
ffmpeg -i original.mp4 -vf format=gray,format=yuv420p control.mp4
ffmpeg -i original.mp4 -vf edgedetect=low=0.1:high=0.3,format=yuv420p control.mp4
```

Los grises conservan la luz y la forma y cambian el color. Los contornos dejan más libertad y son menos fiables.

## Archivos

`<proyecto>_trabajo/` guarda clips, voces y estado: no lo borres si quieres reanudar. `<proyecto>_salida/` tiene los MP4, los SRT y las hojas de contactos.
