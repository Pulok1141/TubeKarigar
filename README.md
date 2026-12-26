# TubeKarigar

**Type a topic, or paste your own words. Get a finished YouTube video, in any of 75 languages.**

It works on your phone, on any computer with a modern browser, and as a Windows app. It writes the script, speaks it in a
natural voice, finds free photos and adds captions that light up word by word. It is free: no subscription, no watermark, no bank card.

**Start in one step**

- **Phone or computer:** open **[tubekarigar.vercel.app/make](https://tubekarigar.vercel.app/make/)**, paste your words, press **Make the video**. Nothing to install.
- **Windows app:** download **[TubeKarigar-Setup.exe](https://github.com/Pulok1141/TubeKarigar/releases/latest/download/TubeKarigar-Setup.exe)** and double-click it. Everything it needs is inside.
  Windows may warn that it does not know the file yet, because a signature costs money. Choose **More info**, then **Run anyway**.

Developer: **Mahmudul Hasan Pulok**

## What works today

- **Any topic** in 10 kinds of video: explained, story, list, how-to, history, motivation, for children, comparison, advert, and your own idea.
  A free AI writes the script from Wikipedia facts, then checks it a second time. This needs one free key.
- **Your own chat**: one button copies the whole request for your ChatGPT, Claude or Gemini, another one takes the answer back. No key needed.
- **Your own words**: paste any text. This needs no key at all.
- **Read and change the script** before the video is made.
- **75 languages and 309 voices**, with a Listen button. Captions work in every script, also right-to-left and unspaced ones.
- **Shorts** (1080×1920) and **normal videos** (1920×1080), up to about two hours in the Windows app. On the website the limit is 30,000 letters, about half an hour.
- **A clearer, calmer voice**: pauses like a person's instead of a second of silence after every sentence, signs such as %, °C and $ spoken as words,
  and a box where you type how a name should sound.
- **Free photos** from Wikimedia Commons and Openverse with no key, and from Pixabay with a free key. Every photo keeps a licence record, and the credits are written for you.
- **Five ways to fill the screen**: photos, moving clips, both, AI pictures, or a cartoon that the app draws and moves by itself, without a key.
- **Upload to your YouTube channel** from the Windows app (from version 0.2.0), private until you say otherwise, with title, description, chapters, tags, subtitles and a thumbnail.
  Nothing goes up before you approve it, and a broken connection never sends a video twice. Set it up once, for free, on the Setup page.
- **Telegram bot** for the Windows app (from version 0.2.0): send a topic from your phone, get the film back, and approve the upload with a button.
  It obeys only the phone you pair with a one-time code.
- **Free moving clips** from Wikimedia Commons and NASA's archive with no key, and from Pixabay with a free key.
- **One video, many versions**: the other shape with one press, and the same video in any of 75 languages.
- **Your own photos and videos**, on the website and in the Windows app. They never leave your phone or computer.
- **Nine checks** on every video from the Windows app: size, length, black frames, silence, loudness, captions, letters, repeated pictures, licences.
- **Stop and continue** at any time. Finished steps are kept.

## Not built yet

- **Upload from the website**. There you save the video and upload it yourself.
- **Your own recorded voice**, and music from a free source.

The full plan is in [SPEC.md](SPEC.md).

## Videos about any topic

Pasting your own words needs no key. To let the app write about a topic, use your own ChatGPT, Claude or Gemini chat, or add a free Google Gemini key: on the **Setup** page of the Windows app,
or on the website under **Write it for me**. In the Windows app a free Pixabay key makes the photos much better.

User guide: [English](docs/guide.en.md) · [বাংলা](docs/guide.bn.md)

## Good to know

- The voices come from Microsoft Edge's read-aloud service. They sound very natural, but not exactly like a person, and it is not an official service:
  it can change or stop. Another voice takes over when one fails, and Bangla also has an offline voice, which sounds more robotic.
- In the Windows app your keys stay on your PC, encrypted for your Windows user, and the page can be opened from this PC only.
  On the website a key stays in your own browser and goes only to Google.
- The website makes the video inside your browser. It needs a recent one: Chrome, Edge or Samsung Internet of the last few years, or Safari from iOS 16.4.
  Older phones cannot do it. Keep the page open while it works.
- Clips are never taken from YouTube: its terms do not allow downloading other people's videos, also not the ones marked Creative Commons.
- What is sent out: your text to the voice service, your topic to the writing service you added a key for, and search words to the photo sites.
  Google may use what is written on its free plan to improve its products.
- Check facts yourself before you publish. The app lists the claims worth checking.

## For developers

The Windows app also runs from the source: install Python 3.12, 3.13 or 3.14 and double-click `start.bat`, or:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

The tests need no internet: they use small fake services. `tests/test_site.py` also needs Node.

- `tubekarigar/` the Windows app, `site/` the website, `site/make/` the video maker inside the browser, `site/api/voice.py` its voice.
- `python tools/site.py serve` opens the website on this PC. Without `serve` it rewrites `site/make/rules.json`, the language rules both editions share.
- `.github/workflows/windows-app.yml` builds `TubeKarigar-Setup.exe`, installs it on a clean Windows and makes a real video with it.

## Licence

[MIT](LICENSE), © 2026 Mahmudul Hasan Pulok. The included fonts Anek Bangla and Hind Siliguri have their own open licence (OFL), kept beside them in `assets/fonts`.
FFmpeg comes with the `imageio-ffmpeg` package and has its own licence (GPL). The website uses [Mediabunny](https://mediabunny.dev) (MPL-2.0) and,
only in browsers without their own sound encoder, FFmpeg's (LGPL); their licences are in `site/make/vendor`.
