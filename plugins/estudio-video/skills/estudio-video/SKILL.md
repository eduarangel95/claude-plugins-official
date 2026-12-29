---
name: estudio-video
description: Produce vídeos con IA sin suscripción ni créditos, con modelos abiertos y ffmpeg. Úsala cuando el usuario pida crear, animar, editar o montar un vídeo (texto a vídeo, imagen a vídeo, fotogramas clave, personaje consistente, cambiar una zona de un vídeo, anuncio, reel, corto), una alternativa gratuita a Runway o "usa el estudio de vídeo". Also triggers on "make a video", "animate this image", "free Runway alternative".
---

# Estudio de vídeo

Un proyecto es un `proyecto.json` con planos. `scripts/estudio.py` lo valida, genera lo que necesita IA, monta y exporta. Es reanudable: solo rehace los planos que cambian.

Llama al script con su ruta completa (`python3 <carpeta de esta skill>/scripts/estudio.py`) y guarda el proyecto en la carpeta del usuario. Las rutas del JSON son relativas al JSON.

## Flujo

1. **`doctor`**. Averigua si hay GPU antes de prometer nada. Sin GPU NVIDIA de 8 GB no hay generación local.
2. **Brief.** Saca del pedido el objetivo, la duración y el formato. Pregunta solo lo que no puedas suponer; por defecto 16:9, 1080p y 24 fps (9:16 para redes).
3. **Escribe el proyecto** según `references/proyecto.md`. Elige el tipo de plano más barato que sirva:
   - `still`: hay una foto y basta con mover la cámara. No usa IA.
   - `clip`: metraje del usuario. No usa IA.
   - `title`: texto. No usa IA; los modelos escriben mal el texto, así que ponlo siempre aquí.
   - `generate`: movimiento o escena que no existe. Lee `references/prompts.md` antes de escribir los prompts.
4. **`producir --borrador`**. Maqueta a 480p en segundos. Mira la imagen `*_hoja.png`, corrige y enséñasela al usuario antes de gastar tiempo de GPU.
5. **Genera.** Con GPU: `producir`. Sin GPU: `colab` crea un paquete y un cuaderno; el usuario los ejecuta en Google Colab y te devuelve `resultados.zip`, que cargas con `importar`.
6. **Revisa.** Abre la hoja de contactos de cada exportación y lee los AVISOS. Si un plano sale mal, cambia una sola cosa (prompt, `seed` o fotograma clave) y repite `producir`.
7. **Entrega** los archivos de `<proyecto>_salida/`. Di qué planos son generados y qué no quedó bien.

## Reglas

- No uses servicios de pago como sustituto silencioso. Si algo no se puede hacer gratis en esta máquina, dilo.
- Un borrador no es el resultado final: no lo presentes como tal.
- No generes ni alteres vídeo de personas reales sin su consentimiento, ni contenido sexual, ni personajes o marcas de terceros. Crea personajes propios.
- Pide al usuario música y material que tenga derecho a usar.
- "Gratis" significa sin licencias ni créditos. La electricidad, la GPU y los límites de Colab siguen existiendo.

## Referencias

- `references/proyecto.md`: todos los campos, con ejemplo completo.
- `references/prompts.md`: cómo escribir prompts y mantener la continuidad.
- `references/equivalencias.md`: qué función de Runway cubre cada opción, qué falta, modelos y licencias.
