Unchanged files from npm, so that the web edition loads nothing from other sites.

- `mediabunny.min.mjs` and `mediabunny-aac-encoder.min.js`: version 1.66.7, by Vanilagy, MPL-2.0. Source: https://github.com/Vanilagy/mediabunny
- The AAC encoder contains a small build of FFmpeg, see `ffmpeg-LICENSE.md`. It is loaded only in browsers that cannot write AAC sound themselves.
