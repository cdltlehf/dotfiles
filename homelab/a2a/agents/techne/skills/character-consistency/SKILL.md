---
name: character-consistency
description: Composition and edit-prompt guidance for keeping recurring characters visually distinct and consistent across multi-scene image sequences.
when_to_use: Whenever depicting two or more recurring people, establishing a base character or shared scene for follow-up edits, or editing a prior image to change expressions, poses, or props. Skip for unrelated single-shot objects or abstract scenes.
---

# Character consistency and separation

## Multi-subject separation

*   **Contrast every subject**: give each recurring person clearly distinct
    observable contrast (hairstyle, silhouette, outfit style, and color palette)
    so viewers never confuse characters or roles.
*   **Fix spatial layout**: place each subject on a consistent side or depth
    plane of the frame (for example, left foreground vs. right foreground) and
    keep eye lines natural relative to the other subjects.

## Base-image staging

*   **Establish the cast in the base frame**: when subsequent edits will reuse
    the same cast and setting, include all recurring subjects and the shared
    environment in the base image itself rather than attempting to add a new
    person onto a solo portrait later.

## Identity-preserving edits

*   **Anchor what stays unchanged**: in every follow-up edit prompt, explicitly
    state that each subject's face, hairstyle, clothing, lighting, camera
    angle, and background remain unchanged from the reference image.
*   **Describe only the delta**: specify only the intended change (expression,
    gesture, gaze direction, or small prop) so the edit preserves overall
    continuity across the sequence.
