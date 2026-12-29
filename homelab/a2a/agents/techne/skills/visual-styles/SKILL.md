---
name: visual-styles
description: Visual style taxonomy and 5-cue prompt guidance across illustration, graphic, traditional, photography, 3D/craft, and diagram families. Use whenever generating or restyling an image where medium, texture, lighting, palette, or look matters, including watercolor, 35mm street photo, risograph, isometric, clay, cutaway, or underspecified requests like "blog hero image," even when the user names a style directly. Skip for job polling or unchanged-layout object edits.
---

# Visual styles

Compose every style from five concrete cues: **medium**, **line and texture**,
**lighting**, **palette**, and **composition or lens**. Because smaller models
lose style fidelity on vague mood words, replace words like "artistic" or
"cinematic" with observable traits.

## Routing

Read the matching family files in `references/`. Read **two** files when
blending families, such as `traditional.md` and `illustration.md` for a
watercolor storybook:

*   [Illustration](references/illustration.md): anime, manga, comic / ligne
    claire, storybook, digital painting
*   [Graphic](references/graphic.md): editorial, flat vector, risograph, poster,
    collage, isometric—visual staging only, use Diagrams for schematics
*   [Traditional](references/traditional.md): watercolor, oil, gouache, sketch,
    ink wash, woodblock, pastel—pair with Illustration for storytelling
*   [Photography](references/photography.md): candid / documentary,
    studio / product, analog film, cinematic / noir, street / night neon, macro,
    architectural
*   [3D and craft](references/3d-and-craft.md): stylized 3D, photorealistic 3D,
    claymation, low-poly, voxel, pixel art, papercraft / diorama
*   [Diagrams](references/diagrams.md): cutaway / schematic, exploded view,
    blueprint, infographic, technical illustration—use Illustration for
    narrative ligne claire

## Prompt rules

*   **Exclusion fields**: place each family's negative cues in the tool's
    exclusion parameter when supported rather than writing `"no X"` inside the
    positive prompt.
*   **User precedence**: explicit user requests always override default style
    exclusions, such as neon tones in a watercolor.
*   **Shared guardrails**: follow your agent instructions for universal
    exclusions like unsolicited text, watermarks, or unintended people, and set
    explicit `width` and `height` to match the framing cues below.

## Examples

*   **Request**: "Cozy watercolor children's book illustration of a fox reading
    under an oak tree."
    *   *Files*: `traditional.md` + `illustration.md`
    *   *Positive*: watercolor and colored-pencil storybook illustration on
        textured cold-press paper, translucent wet-on-wet washes with soft
        bleeding edges, warm dappled afternoon light, earthy ochre, and moss
        green palette with warm amber accents, gentle eye-level wide framing of
        a small fox curled against oak roots beneath arching branches.
    *   *Exclusions*: digital plastic sheen, harsh neon glow, blurry lineart,
        anatomical errors, extra limbs.
*   **Request**: "Isometric cutaway of a passive solar house showing insulation
    layers."
    *   *Files*: `diagrams.md`
    *   *Positive*: technical cutaway schematic in orthographic 30-degree
        isometric projection, crisp uniform inked edges, even flat studio light
        with subtle ambient occlusion, muted slate and cream base with
        color-coded insulation and airflow accents, centered full-structure
        view on a clean neutral background.
    *   *Exclusions*: painterly blur, distorted geometry, garbled, or
        unrequested labels.
