# Equivalencias con Runway

Implementación propia. No contiene código, modelos, marca ni interfaz de Runway, y no está afiliada a Runway. Del análisis salen las funciones; el diseño y el código son nuestros.

## Cómo produce Runway

Visto en su SDK público (`runwayml/sdk-python`) en diciembre de 2026:

- Todo es una **tarea asíncrona** con estados PENDING, THROTTLED, RUNNING, SUCCEEDED, FAILED y CANCELLED.
- Hay un **modelo por función**: Gen-4.5 (vídeo desde texto o imagen), Aleph 2 (editar vídeo con instrucciones y fotogramas clave), interpretación de personajes, voz, música, sonido, HDR.
- Encima, **Workflows** encadena modelos y **Apps** los empaqueta para una tarea.
- Se cobra **por segundo generado**. Consulta los precios vigentes en su web.

## Qué cubre este estudio

| en Runway | aquí | estado |
|---|---|---|
| texto / imagen a vídeo | `generate`, `first_frame` | sí; calidad y resolución menores |
| fotogramas clave | `first_frame` + `last_frame` | sí |
| referencias de personaje | `characters` | sí; parecido menos fiable |
| extender | `continue_from` | sí |
| control de cámara | `camera` | en `generate` es una indicación, no un control exacto |
| editar vídeo por instrucciones (Aleph) | `source` + `mask`, o `control` | parcial: requiere máscara o vídeo guía |
| tareas y Workflows | `proyecto.json` con estado reanudable | sí |
| voz | Piper, local | sí |
| subtítulos, montaje, formatos | ffmpeg | sí |
| captura de interpretación (Act-Two) | | no |
| música y efectos de sonido | archivo del usuario | no se generan |
| ampliación con IA, HDR | escalado Lanczos | no |

## Modelos

| nivel | modelo | uso | salida nativa |
|---|---|---|---|
| lite | Wan2.1-VACE-1.3B | todos los modos | ~480p, 16 fps |
| standard | Wan2.2-TI2V-5B | texto e imagen a vídeo | ~720p, 24 fps |
| max | Wan2.1-VACE-14B | todos los modos, con descarga a RAM (muy lento) | ~480p, 16 fps |

En `standard`, los demás modos usan el modelo de `lite`. Todo se escala y se interpola a la resolución del proyecto.

## Licencias

- Los repositorios de Wan 2.1 y VACE declaran Apache 2.0. Confirma la ficha de cada modelo antes de un uso comercial.
- Piper es GPL-3.0 y se ejecuta como programa aparte. Cada voz tiene su propia licencia: mira su MODEL_CARD.
- Se descartó LTX-2: su licencia comunitaria pone condiciones a empresas según sus ingresos.
