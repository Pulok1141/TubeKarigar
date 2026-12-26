# TubeKarigar: the agreed plan

Developer: **Mahmudul Hasan Pulok**

An all-in-one YouTube video maker and uploader: a Windows app for a laptop with no strong GPU, and a website that makes the video
inside the visitor's own browser, on phones too.
Give it **any topic, in any of 75 languages**, or your own words. It writes the script, speaks it in a natural voice,
finds free pictures and clips, renders the video, shows it to you, and uploads it to YouTube after you approve.

This file is the source of truth for what gets built. `README.md` says what works today.

Made for creators everywhere. No topic is built in. Bangla gets extra care, because the paid tools do it badly.

## Goal

- Any topic or your own words in, finished video out, in all 75 languages (309 voices) that the free voice service really offers.
  Not “100 languages”: no free service was found that offers 100 with a natural voice.
- **Totally free, always.** No paid service, no trial that turns into a bill, no step that needs a bank card.
- Your own ChatGPT, Claude or Gemini chat can write the script by copy and paste. Somebody who already pays for a Claude or ChatGPT API key may add it. It is marked as paid, never needed and never suggested.
  A service without a permanent free tier is not used. If one free service fails or runs out, use the next one.
- Nothing is published until it is approved, on the dashboard or in Telegram.
- The app says which keys it needs, where to get each one, and tests it.

## Stack

Python 3.12 to 3.14, Flask with plain HTML/CSS/JS, FFmpeg with libass (`imageio-ffmpeg`), one folder and one
`job.json` per video, `edge-tts`, `sherpa-onnx==1.13.8`. Installed with one file (`TubeKarigar-Setup.exe`, built and tested on GitHub), or started from the source with `start.bat`.
No Docker, Redis, Celery, Electron or paid service.

**Website** (`site/`): plain HTML/CSS/JS. The browser draws and encodes the video itself (WebCodecs, Mediabunny), so no server renders anything
and photos stay on the device. Only the voice comes from a small Python function on Vercel's free plan. Both editions share one set of language rules
(`site/make/rules.json`, written by `tools/site.py`), and a test compares them in all 75 languages.

## Pipeline

`script → voice → pictures → render → approve → upload`

- Each step saves its result with a hash of its input. A restarted job continues where it stopped.
- Each shot is rendered to its own file with captions burned in, then joined without re-encoding.
  Changing one picture re-renders only that shot.
- The laptop's hardware video encoder is used only if a real test encode works here and it is actually faster.
- Each AI, voice and picture service is a small plug-in in a list, so a new one can be added without touching the core.
- One job at a time. Files are written atomically. Windows is kept awake while a job runs.

## Staying strong

- **Start-up self-check**: FFmpeg, fonts, disk space, voices and keys are checked each time; every problem is explained in plain words.
- **Smart retries**: a failed request waits and tries again; a service that keeps failing is rested for a while and the next one is used.
- **Watchdog**: a render or download that freezes is stopped and tried once more on its own.
- **Final video check**: length, black frames, silence, loudness, captions and licences, before anyone is asked to approve.
- **Full offline mode**: with the offline voice installed, a whole video can be made with no internet, using drawn backgrounds.
- **One copy at a time** works on the same videos. A damaged file is set aside and never stops the app.

## Services and order

| Job | Order |
|---|---|
| Script | Gemini → Groq → OpenRouter free models → Cloudflare Workers AI |
| Voice | Edge voices → offline Bangla voice. Next: Gemini's voice, an offline English voice, your own recording. Optional later: Kaggle GPU |
| Pictures | Pixabay + Wikimedia Commons (no key) + Pexels (old keys only) together → Openverse (no key) → drawn background. Next: own files first, AI picture (Cloudflare FLUX) before the drawn background |
| Music | Own files → free-licence source with a licence record (step 6) |
| Control | Telegram bot, long polling |
| Upload | YouTube Data API v3, OAuth desktop client, resumable upload |

### Facts checked on 25 December 2026 (check again before relying on them)

| Fact | Where |
|---|---|
| Uploads from unverified API projects are **not** forced to private; 100 uploads a day in their own bucket. Read the real status back after each upload. | YouTube `videos.insert` docs |
| Google login for an app left in "Testing" stops working after 7 days. | Google OAuth 2.0 docs |
| Pexels: "New API key issuance is currently paused". Old keys only. | pexels.com/api |
| Pixabay: 100 requests per 60 s, results must be cached for 24 h, videos included, **no music API**. | pixabay.com/api/docs |
| Openverse without a key: **10 searches a day** (other calls 1,000 a day). | Its own `x-ratelimit` headers |
| Wikimedia allows **10 requests a minute** to an app that names no contact address, and **200** with an email or website in its User-Agent. At most 3 at once. New in 2026, may change. | mediawiki.org, Wikimedia APIs/Rate limits (read 26 December 2026) |
| Wikimedia's photo search often answers "too busy" for minutes at a time. Its albums (categories) and Wikipedia still answer, so the app uses those. | Seen live, 26 December 2026 |
| Groq's published table shows 10 requests a minute and 100 a day per model. The page does not say clearly which plan that is. | console.groq.com/docs/rate-limits |
| Cerebras has no permanent free tier. Not used. | Cerebras docs |
| Hugging Face: Docker and ordinary Gradio Spaces now need the paid PRO plan. Not used. | Its own Spaces page (26 December 2026) |
| OpenRouter free models: 20 a minute, 50 a day (1,000 after buying 10 credits). | OpenRouter docs |
| Edge Bangla voices return the start and end of every word, including digits. | Measured here |
| The offline Bangla voice has no `৭` or `৯` in its letter list, so digits must become words. | Measured here |

Model names retire often: ask each provider for its list instead of hard-coding one name.

## Script rules

- Background text from Wikipedia first; write only from it or from certain facts; list the claims to check.
- First sentence: the most surprising fact, under 14 words. No greeting, no channel intro, no filler.
- Rotate the structure: mystery, myth, story, how, contrast, countdown.
- Ask for the maker's own angle and build the video around it.
- Written in the language itself, never translated from English.
- Every scene: narration, a 2 to 5 word key fact, concrete English search phrases.
- The script can be read and changed before the video is made. Your own words can be used instead, with no key.
- Draft, then a critique-and-rewrite pass, with a list of banned filler phrases.
- Say so visibly when a weaker fallback model wrote the Bangla.

## Voice and text rules

- Voice quality labels are honest. The offline Bangla voice is a backup, not premium.
- Edge is an unofficial service and can break; the app says so.
- Never change voice in the middle of a video: if an engine fails, redo the whole voice step with the next.
- NFC text. Bangla sentences split on `।`. Numbers, %, ৳ and Latin words become Bangla words for the offline voice.
- Every engine returns start and end times for each word.
- The free voices skip many signs (−, –, °C, %, $, €, km) and pause for a second after each sentence in most languages. So signs are
  written out as words before the voice reads them, and long pauses are shortened to 0.35–0.65 s without cutting any sound.
- A name the voice gets wrong is written once per language (“Worcester = Wooster”). Captions keep the real spelling.

## Look and sound

- Shorts 1080×1920, normal videos 1920×1080, 30 fps, H.264.
- New picture every 2 to 3 s (Shorts) or 3 to 5 s, cut at the start of a word. Something changes in the first 3 s.
- Still pictures always move slowly. Never the same picture twice in one video; a ledger avoids reuse across videos.
- A picture too small to fill the frame goes on a designed card over its own darkened, blurred copy.
- Captions 2 to 4 words for Shorts, current word highlighted, thick outline, away from YouTube's buttons.
- All text goes through libass with bundled open-licence fonts. Never `drawtext` or Pillow for Bangla in videos.
- FFmpeg runs inside the job folder with relative paths.
- Music about 20 dB under the voice with ducking. −14 LUFS, peak −1 dB.

## Safety rules (not optional)

- A licence record for every picture and track: source, author, licence, link. Credits go into the description.
- From Openverse and Wikimedia: only CC0, public domain and CC BY.
- From NASA's archive: only NASA's own films with plain views. No interviews, no recognisable people as the subject, nothing with another maker's copyright.
- Nothing is downloaded from YouTube. Its terms forbid it, also for videos marked Creative Commons.
- Charts, logos and photos of political events come last, and general words (“ceremony”, “people”) are never searched alone.
- `containsSyntheticMedia` is set when realistic AI pictures are used, with a switch.
- Warn above 25% repeated phrases against older scripts.
- Automatic videos: 1 a day by default, never more than 3. No bulk button.
- The dashboard listens only on 127.0.0.1, checks the Host header and needs a custom header on every change.
- Keys stay in `data/config.json`, encrypted with Windows' own protection (DPAPI) for this Windows user.
  Never printed, logged or committed. A copied file is useless on another PC, so a restore asks for the keys again.
- The Telegram bot obeys only the chat paired with a one-time code.
- Replies to comments are drafts. Nothing is posted without approval.

## What makes it better than the paid tools

1. **Global, and the best at Bangla**: natural narration, correct joined letters, numbers read properly, clean captions.
2. **Free, no watermark, on your own laptop.**
3. **Scripts you can trust**: every script shows its sources, and a second AI checks each claim against them before the voice is made.
4. **Runs from your phone** through Telegram.
5. **Open source** (MIT licence), on GitHub as `Pulok1141/TubeKarigar`.
6. **Your human touch**: your own recorded voice and your own clips drop into any video.
7. **Ready-made styles**: history, science, news explainer, kids' story.
8. **Speed that is measured**: the time each step took is saved with every video. Goal: topic to finished Short in under five minutes.

Outside the code, for the creator: a showcase Bangla channel made with the tool, short Bangla tutorials, and a user group.

### Making the voice sound human

- Done: pauses that differ from sentence to sentence, signs and units spoken as words, a pronunciation list, twice the sound quality, a clearer tone.
- Step 5: Gemini's voices with spoken directions for mood and pace; the same line played in every voice so the best is chosen by ear;
  gentle breaths; recording your own voice line by line, which stays the most human of all.

## Order of work

The core comes first and must work perfectly. Extras follow one at a time, each tested before the next.
The order (December 2026): reach the first real private upload soon, and postpone the rest.

| Step | What | State |
|---|---|---|
| **1** Foundation | Settings, setup page with a real test per key, self-check, subtitles, meters | done |
| **2** Any topic, any language | AI script with fallback and review, own words, script shown before the video, 75 languages, Pixabay and Pexels photos | done; writing with a real key still to be tried |
| **Website** | Videos made in the browser on phones and computers | done |
| **3** YouTube | Connect, **private upload after approval**, title, description, subtitles, thumbnail, **login-expiry warning** with one-click reconnect, upload pack for manual upload, privacy policy page | built and tested with a stand-in for Google; the first real upload and the privacy page are open |
| **4** Easy to install | **One-click Windows installer** (done), **backup and restore**, safe updates | started |
| **5** Voice without one weak point | Gemini's voice, an offline English voice, **your own recording line by line**, voice comparison | pronunciation list and polish done |
| **6** Your own touch | Own clips and photos (done), change one picture, script editor with versions, spelling check, your own angle, **picture match check**, video clips, licensed music, reuse ledger | |
| **7** Phone | Telegram control and approval, daily schedule, content calendar, topic queue | the bot is built and tested with a stand-in for Telegram; schedule, calendar and queue are open |

## Saved ideas, for later

Nothing here is lost, and nothing here is started before the steps above work.

- **Quality**: topic finder (official data, no scraping), script score, ready-made styles, brand kit, 2 to 3 thumbnail choices, SEO score, chapters,
  simple timeline (trim, reorder or drop scenes), **one topic giving a Short and a normal video**, long video to Shorts.
- **Growth of a channel**: several channels, analytics, comment helper (drafts only), titles and descriptions in several languages, best upload time.
- **Offline**: a small local AI through Ollama for writing, more offline voices.
- **The app itself**: the dashboard in Bangla and more languages, an in-app feedback button, a count of how many videos finish without an error (kept on your PC).
- **Optional “Made with TubeKarigar” credit**: built, off by default.

### For the launch (only after the creator says so)

- A clear GitHub page with an English README and a short video; Product Hunt and “Show HN”; r/NewTubers, r/selfhosted, r/Python; a Dev.to or Medium post; creator reviews.
- 10 to 20 real creators try it early, before any big launch.
- Short clips made with the app on TikTok, Reels and Shorts; Facebook groups of Bangladeshi and Indian creators; university workshops; a tutorial channel in Bangla and English.
- Community: GitHub Discussions or Discord, feature voting, a showcase gallery, quick replies, regular update notes. Open source for good; GitHub Sponsors can be optional.
- Once the project has a public page, put its address into `PROJECT_URL` in `tubekarigar/__init__.py`: Wikimedia then allows 200 instead of 10 requests a minute for everybody.
- YouTube's rules forbid “YouTube”, “YT” or “You-Tube” in an app's name. “Tube” alone is not mentioned there.

Every step ends with tests that run without internet, and with real frames looked at by eye.
README, changelog, licence and the user guide (Bangla and English) are kept up to date.
YouTube permissions are asked for once, when the upload is built.

## Gaps found, with the step that fills them

- **3**: never upload the same video twice after a retry (upload session and video id are saved); title 100, tags 500 and
  description 5,000 character limits checked first; the “made for kids” answer, category, language and AI-disclosure set on purpose,
  never guessed; choose a publish time; the privacy policy page Google asks for before the app can leave “Testing”.
- **4**: licence notices for FFmpeg and every library in the installer.
- **6**: a warning when a free photo shows a recognisable person or a brand: a free licence covers the photo, not the person in it;
  a warning on sensitive topics (health, elections, real people); undo in the editor.
- **7**: the PC's own time zone; a clear message if the PC was off at the planned time.

## Not now

AI video clips, voice cloning, several users, scraping.
