---
name: audio-pacing
description: Pacing, voice-assignment, and subtitle-timing guidance for multi-speaker speech synthesis and concatenating multiple audio clips.
when_to_use: Whenever synthesizing dialogue with multiple speakers, combining separate spoken clips into one track, or timing subtitles after audio assembly. Skip for single-clip narration or audio-only inspection.
---

# Multi-speaker audio pacing

## Voice consistency

*   **Assign distinct voices per speaker**: select different available voices
    for each speaker so turns are immediately distinguishable, and reuse each
    speaker's assigned voice consistently across all of their lines.

## Inter-clip pauses

*   **Avoid zero-gap joins between turns**: when concatenating separate spoken
    lines or speaker turns, insert a brief natural silence pause between clips
    so speech breathes cleanly—shorter for rapid back-and-forth exchanges and
    slightly longer between major topic shifts or closing beats—unless the
    caller explicitly asks for continuous, gapless concatenation.

## Subtitle timing order

*   **Transcribe the final assembled track**: generate timed subtitles only
    after concatenating all clips and pauses so cue timestamps reflect the
    real gaps and final durations.
