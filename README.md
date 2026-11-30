# Grab · Video Downloader

A multi-site video downloader for Windows. Paste a link and save it as **video (MP4)** or **audio (MP3)**, one at a time or a whole list at once.

It works with YouTube (videos, Shorts and playlists) and the other sites [yt-dlp](https://github.com/yt-dlp/yt-dlp) supports. It's built with Python and PySide6 (Qt), and ffmpeg does the merging and converting.

![The Download page with a fetched video and two downloads](docs/images/download.webp)

> The videos, channels and links in these pictures are made up.

**Contents:** [What it does](#what-it-does) · [Install](#install) · [How to use it](#how-to-use-it) · [Settings](#settings) · [When something fails](#when-something-fails) · [Your data](#your-data) · [For developers](#for-developers)

## What it does

| Feature | What you get |
|---|---|
| **Single download** | Paste a link, then pick the format, quality and folder. Sizes are shown first |
| **Batch mode** | Paste many links, fetch them 3 at a time, then download them all |
| **Playlists** | A playlist link opens into one row per video in Batch mode |
| **Clipboard watcher** | Copy a video link anywhere and a small popup offers to download it |
| **Drag and drop** | Drop a link or a `.txt` list onto the window |
| **Import and export** | Load or save link lists as `.txt` files |
| **Schedule** | Choose a start time, a stop time or both |
| **Resume and retry** | Unfinished downloads carry on after a crash, restart or lost connection |
| **Already downloaded** | Grab warns you before downloading the same video twice |
| **File names** | Build your own naming pattern, with a live preview |
| **Smooth seeking** | Fixes videos that turn blocky when you skip ahead |
| **Dark and light themes** | Switch in Settings |

Grab doesn't get around DRM or paywalls. Only download videos you have the right to save, and follow each site's terms.

## Install

You need Windows and **Python 3.11 or newer**. Run these in the project folder.

1. Set up Python's packages:

   ```powershell
   python -m venv .venv
   ```

   ```powershell
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

2. Get ffmpeg (about 100 MB). The script checks the download and puts `ffmpeg.exe` and `ffprobe.exe` in `bin\`:

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\get_ffmpeg.ps1
   ```

3. Start Grab:

   ```powershell
   .venv\Scripts\python main.py
   ```

**To make a single `Grab.exe`** that includes ffmpeg, do step 2, then run:

```powershell
.\build.bat
```

The result is `dist\Grab.exe`.

## How to use it

### Download one video

1. Copy the video's link and press **Ctrl+V** in Grab. It fetches the title, picture and sizes.
2. Choose **Video · MP4** or **Audio · MP3**, then a quality.
3. Check the **Save to** folder. The file name is shown under it.
4. Press **Download** or **Enter**.

When it's done, click the picture to play the file, or press **Open folder**.

### Download many videos

![Batch mode with a list of links and the fetched videos](docs/images/batch.webp)

1. Turn on **Batch mode** at the top right.
2. Paste your links, one per line. Lines starting with `#` are ignored. Duplicates turn amber and invalid lines turn red.
3. Press **Fetch all** or **Ctrl+Enter**.
4. Untick anything you don't want, and set the format and quality for all.
5. Press **Download all**.

![The bottom of Batch mode, with the options for every video](docs/images/batch-bottom.webp)

The icons on the Links card **import** a `.txt` list or **export** all, only ready or only failed links.

### Copy a link anywhere

![The Link copied popup](docs/images/clipboard-popup.webp)

Copy a video link in any app and this popup appears at the bottom right. Pick a quality and press **Download**, or **Add to batch**. It closes after 8 seconds, and waits while your mouse is over it.

With Batch mode on, copied links go straight into the list instead.

### Drag and drop

Drag a link from your browser, or a `.txt` file of links, onto the window. A single link is fetched right away. A list turns on Batch mode.

### Follow your downloads

![The Queue page with downloads in every state](docs/images/queue.webp)

The **Queue** page shows every download. You can pause, resume, cancel or retry each one, or use **Pause all** and **Resume all**. If the connection drops, Grab waits and tries again by itself.

### Download later

![The Schedule dialog](docs/images/schedule.webp)

Press **Schedule** (or **When** in Batch mode) and turn on what you need:

- **Start at:** waits until that time.
- **Stop at:** pauses whatever isn't finished, so you can resume it later.

Grab must be running, in the window or in the tray, for a download to start on time. If it was closed, it checks the schedule the next time it opens.

### Avoid downloading twice

![The You already downloaded this dialog](docs/images/already-downloaded.webp)

Grab recognises a video even when the link is written differently, such as `youtu.be` and `youtube.com`. Tick **Remember my choice** to stop being asked.

### Find old downloads

![The History page](docs/images/history.webp)

**History** lists everything you've downloaded. Search it, play a file, open its folder, or move the file to the Recycle Bin. Removing a row keeps the file.

### Shortcuts

| Key | What it does |
|---|---|
| **Ctrl+V** | Paste a link and fetch it |
| **Enter** | Fetch the link, or start the download once it's fetched |
| **Ctrl+Enter** | Fetch all links in Batch mode |

## Settings

Changes are saved as you make them.

![All of Grab's settings](docs/images/settings.webp)

| Setting | What it does | Default |
|---|---|---|
| **File names** | | |
| Template | Pattern for file names. Uses `{channel}` `{title}` `{quality}` `{site}` `{date}` `{id}` | `{channel} - {title} [{quality}]` |
| **Downloads** | | |
| Default folder | Where new downloads are saved | `Downloads\Grab` in your user folder |
| Default quality | Falls back to the next lower one if needed | Best |
| Default format | MP4 video or MP3 audio | MP4 |
| Max simultaneous downloads | 1 to 5 | 2 |
| Cookies from browser | Uses your own signed-in Chrome, Edge or Firefox for videos your account can already watch | Off |
| Download over HTTP/3 | Uses QUIC where the server supports it | On |
| Re-encode for smooth seeking | Only for videos that look blocky after skipping. Uses your graphics card if it can | On |
| **Clipboard and drag & drop** | | |
| Watch the clipboard | Shows the popup when you copy a video link | On |
| Add copied links to batch | Skips the popup when Batch mode is on | On |
| Accept dropped links and .txt files | Turns drag and drop on or off | On |
| **Already downloaded** | | |
| When a link is already in History | Ask me, always skip or always download | Ask me |
| Clear History | Forgets every link. Your files stay | |
| **Resume and retry** | | |
| Resume unfinished downloads | Continues them when Grab starts | On |
| When the connection drops | How many times to try again | 10 |
| Wait between attempts | Seconds between tries | 30 |
| **Schedule and closing** | | |
| Keep the PC awake | Only while a scheduled download runs | Off |
| Keep running in the tray | Closing the window hides Grab instead of quitting | Off |
| **Updates** | | |
| Check for yt-dlp updates on startup | Tells you when a newer yt-dlp is out | On |
| Update yt-dlp now | Installs it. Restart Grab afterwards | |
| **Appearance** | | |
| Theme | Dark or light | Dark |

![The Download page in the light theme](docs/images/light-theme.webp)

## When something fails

| What you see | What to do |
|---|---|
| A site can't be read | Press **Update yt-dlp now** in Settings and restart Grab. Sites change often |
| The video needs a sign-in | Turn on **Cookies from browser**, if your account can watch it |
| A cookie error | Close Chrome or Edge, then try again |
| **ffmpeg not found**, bottom left | Run step 2 of [Install](#install) |
| **Waiting for connection** | Nothing. Grab keeps trying, then shows **Retry** |
| A download starts over after a pause | Normal for some sites that send video in many small pieces |

## Your data

Everything stays on your PC, in `%APPDATA%\Grab\`:

- `grab.db` holds your settings, unfinished downloads and History. History keeps details such as the title, link and file location, never the video.
- `ytdlp\` holds a newer yt-dlp, if you updated it.
- `error.log` records unexpected errors.

## For developers

```
main.py        starts the app, and keeps only one copy running
core/          downloading, queue, schedule, History and settings
ui/            the window, pages, popups and dialogs
ui/widgets/    smaller reusable parts
assets/        icons
tools/         gets ffmpeg and makes the app icon
docs/          pictures and the testing checklist
build.bat      builds Grab.exe with PyInstaller
```

- [CLAUDE.md](CLAUDE.md) explains how the code fits together and what to watch out for.
- [docs/testing.md](docs/testing.md) lists how to check each feature by hand.
