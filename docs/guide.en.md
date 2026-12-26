# TubeKarigar: user guide

[বাংলা](guide.bn.md)

## 1. Start it

**On a phone or any computer:** open [tubekarigar.vercel.app/make](https://tubekarigar.vercel.app/make/). There is nothing to install. Keep the page open until the video is ready.

**The Windows app:** download [TubeKarigar-Setup.exe](https://github.com/Pulok1141/TubeKarigar/releases/latest/download/TubeKarigar-Setup.exe) and double-click it. If Windows shows a blue window, choose **More info**, then **Run anyway**: it does not know the file yet, because a signature costs money.
TubeKarigar opens in your browser by itself. Later, open it with its icon on the desktop. A black window stays in the taskbar while you work. **Closing it stops the app.**

The rest of this guide is about the Windows app. The website works the same way, with fewer choices.

## 2. Your first video, with no key

1. Choose **My own words**.
2. Type a title and paste your text. A Short of 45 seconds is about 650 letters.
3. In **Show pictures of**, type a few English words, for example `coffee beans, busy café`.
4. Choose **Short** or **Normal**, the language and the voice. **Listen** plays the voice.
5. Press **Make the video**. It takes about a minute for a Short.

### When the voice says a name wrong

Open **Does the voice say a name wrong?** and write one name per line, with the way it sounds: `Worcester = Wooster`. The captions keep the right spelling.

### Pictures and headings for each part

Put these on a line of their own, above the part they belong to:

```
[old boat, river]
# Life on the river
The boats leave at dawn. By noon the market is full.
```

- `[ … ]` says which pictures to show from here on.
- `# …` shows these words at the top of the screen.

### Your own photos and videos

Press **Use my own photos or videos** and choose up to 200 files. They are shown first, in the order you chose them, and a video plays on from shot to shot, without its sound.
Where you name pictures with `[ … ]`, free ones follow after yours. Without names, your own files fill the whole video. In the Windows app they stay on your PC, on the website in your browser.

### Moving clips

**Moving clips** come from Pixabay (with your free key), Wikimedia Commons and, for space, the Earth, storms and rockets, from NASA's archive. The last two need no key.
Where no free clip fits, a photo is shown that moves slowly.

Can the app take clips from YouTube? No. YouTube's terms do not allow downloading other people's videos, also not the ones marked “Creative Commons”, unless YouTube itself offers the download. A copy could cost you your channel.
Your own videos are fine: use the file from your phone or computer. Many Creative Commons films are also kept on Wikimedia Commons with a checked licence, and there the app does find them.

### The same video once more

Under a finished video, **Make it once more** has two shortcuts:

- **Also as a Short** or **Also as a normal video** makes the other shape with the same words and pictures.
- **The same video in another language**: choose one of 75 languages. With a free writing key one press is enough. Without a key, copy the request into your own ChatGPT, Claude or Gemini and paste the answer back.

Read a translation before you publish it, or ask somebody who speaks the language. The first video stays as it is.

## 3. Videos about any topic

There are two free ways. With a free key, every script needs one press. With your own chat, you need no key at all.

**With a free key** (about two minutes, no bank card):

1. Open **Setup** and choose **Google Gemini**. Press **Create my free Google Gemini key**, copy the key on Google's page, come back and press **Paste my key**. The app tests it at once.
2. Go back to **Studio**, choose **Write it for me** and type a topic.
3. Press **Make the video**, or **Show me the script first** if you want to read and change it.

**With your own ChatGPT, Claude or Gemini** (no key, up to 10 minutes of video):

1. In the Studio choose **Write it for me**, type the topic and open **Write it with my own ChatGPT, Claude or Gemini**.
2. Press **Copy the request**, open your chat, paste it and send it.
3. Copy the whole answer, come back and press **Paste the answer**. The script appears, and you can change it.

A ChatGPT or Claude subscription does not include an API key, so this is the way to use one you already pay for. Setup also takes paid Claude and ChatGPT API keys. Nobody needs them, and each script costs money there.

Never paste a key anywhere except on the Setup page.

## 4. When it is ready

- Watch it to the end. Look at **Facts to check yourself**.
- **Save video**, **Save subtitles** and **Save credits** put the files on your PC. Paste the credits into your YouTube description.
- **Change the words** puts the text back into the form. **Look for photos again** searches once more.

### Upload to YouTube

Once, and free, in about ten minutes: open **Setup → YouTube upload** and follow its five steps. Each step has a link to the right page at Google. At the end, press **Connect my channel** and allow YouTube on Google's own page.

- If Google offers **Personal** under “Audience”, choose it. With **External** you must add your own email as a test user, and Google asks you to sign in again every 7 days. The app tells you when.
- If Google says that it has not checked this app: the app is your own project. Press **Continue**, or **Advanced** and then **Go to…**.

After that, under every finished video:

1. Look at the title, the description with the credits, the tags and the thumbnail. Change what you like.
2. Say whether the video is made for children. YouTube asks this for every video, and only you can answer it.
3. Press **Approve and upload**. The video is **private**, unless you choose something else or a time for publishing.

If the internet breaks off or you close the app, the upload goes on where it stopped. The same video is never sent twice. Later you can press **Make it public** in the same place.

### From your phone, with Telegram

Free, and set up once, in about two minutes: open **Setup → Telegram bot** and follow its four steps. At the end, press **Pair my phone**, scan the code with your phone's camera and press **Start**.

- Send the bot a topic, or paste your own words. Choose shape, language, voice and pictures with the buttons, then press **Make the video**.
- The film comes to your phone. Press **Upload to YouTube**, look at the title and description, and say whether it is made for children. It goes up as **private**. **Make it public** asks once more.
- The bot obeys only the phone you paired. Everybody else gets no answer.
- Your computer does the work, so it must be on, with TubeKarigar open.
- Telegram lets a bot send 50 MB. For a longer film you get a smaller copy, and the sharp one is on your computer.

## 5. If something goes wrong

| What you see | What to do |
|---|---|
| Drawn backgrounds instead of photos | The photo sites were busy. Press **Look for photos again** a few minutes later, or add a free Pixabay key |
| Photos that do not fit | Name them yourself in `[ … ]`, in English, with things a camera can see |
| “No writer could finish the script” | The free limit is used up. Add a second writing key in Setup, or try again later |
| “The voice did not answer” | Check the internet connection and press **Continue** |
| “TubeKarigar is not answering” | The black window was closed. Open TubeKarigar again. Your videos are still there |

## 6. Where things are

Your videos and settings are in the folder `%LOCALAPPDATA%\Programs\TubeKarigar\data`: paste that into the address bar of a Windows folder. Copy the folder to keep a backup. Installing a new version or removing the app leaves it alone. Keys do not work on another PC: add them there again.
