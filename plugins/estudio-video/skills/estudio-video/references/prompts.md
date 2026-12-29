# Prompts

Escríbelos en inglés: los modelos Wan entienden inglés y chino mejor que español. La narración y los títulos van en el idioma del usuario.

**Estructura:** sujeto y aspecto → una acción → lugar → luz. La cámara va en `camera` y el estilo común en `style`; no los repitas en el prompt.

> A ceramicist with clay-covered hands shapes a tall vase on a spinning wheel, in a sunlit workshop, dust floating in the window light

- **Una acción por plano.** Dos acciones son dos planos.
- **Describe lo que se ve**, no la intención: "her shoulders drop, she exhales", no "she feels relief".
- **Afirma.** Lo que no quieres va en `negative`, no como "no people".
- **Con `first_frame`**, describe solo el movimiento: la imagen ya fija sujeto y escena.
- **Con dos fotogramas clave**, que compartan encuadre y luz; si difieren mucho, el modelo salta.

## Continuidad

1. Describe el personaje una vez en `characters`; se añade literal a cada plano.
2. Pon una o dos imágenes de referencia limpias, con fondo liso. Más referencias consumen memoria y se mezclan.
3. Usa `continue_from` para la misma toma, y corte normal para cambiar de ángulo. Tras dos o tres extensiones la imagen se degrada: corta.
4. Mantén `style` y `seed` iguales entre variaciones de un mismo plano.

## Si sale mal

| problema | prueba |
|---|---|
| casi no se mueve | un verbo físico concreto; `camera: tracking` o `push_in` |
| caras o manos deformes | plano más cerrado, menos personas, otra `seed` |
| ignora la referencia | descripción más corta, coherente con la imagen |
| parpadeo | movimiento más lento, plano más corto |
| texto ilegible | quítalo del prompt y usa `title` |
