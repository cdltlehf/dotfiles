---
name: camera-motion
description: Cinematography guidance for animating still scene images with varied Ken Burns camera movement, beat-synced clip timing, and pacing-matched transitions.
when_to_use: Whenever animating still images into video clips, sizing clip durations against narration or subtitles, choosing camera movement (zoom, pan, tilt, or drift), or selecting transitions between scenes. Skip for static-image requests or audio-only inspection.
---

# Camera motion, timing, and transitions

Animate still scene images with intentional, subtle camera movement rather
than leaving them static, unless the caller explicitly requests static frames.
Map each chosen movement to whatever camera-motion parameters your video tool
provides.

## Clip timing and beat alignment

*   **Follow cue boundaries, not equal splits**: when timed subtitles or
    scene-to-beat mappings are available, size each clip so scene changes land
    on sentence, speaker-turn, or narrative-beat boundaries rather than
    dividing total audio duration evenly across clips.
*   **Preserve full coverage**: account for transition overlap when sizing clip
    durations so the sum of clip durations covers `audio duration + total
    transition overlap across all joins`, keeping the assembled video at least
    as long as the audio.

## Movement choices

*   **Slow push-in** (hook, key reveal, focal subject): ease gradually from a
    wider frame into the subject to draw attention.
*   **Slow pull-out** (closing beat, establishing context): start slightly
    tighter and widen smoothly back to the full frame.
*   **Gentle pan** (horizontal sweep across a wide subject or scene): drift
    horizontally while zoomed in slightly so frame edges never expose gaps.
*   **Gentle tilt** (vertical framing, tall architecture or portraits): drift
    vertically along the subject while zoomed in slightly.
*   **Subtle diagonal drift** (transitional middle beats): combine a modest
    zoom-in with a small shift in focal point for organic motion.

## Sequencing rules

*   **Vary adjacent shots**: avoid repeating the same move on consecutive
    scenes. Pair energetic openings with a push-in, middle beats with gentle
    pans, tilts, or drifts, and endings with a calm pull-out.
*   **Keep motion restrained**: favor smooth acceleration and deceleration
    with modest zoom and shift amounts so subtitles and subjects remain
    comfortable to read.

## Transitions

*   Match transitions to pacing: soft fades or dissolves for continuity across
    related beats, directional slides or wipes for distinct topic/time shifts,
    and clean cuts only when requested or when fast pacing calls for it.
