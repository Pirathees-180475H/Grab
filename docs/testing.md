# Testing Grab by hand

There are no automated tests. Work through the part you changed, using short videos.
The links below are ordinary public YouTube videos.

## 0. Single download (base app)
1. Copy `https://www.youtube.com/watch?v=jNQXAC9IVRw`, open Grab and press **Ctrl+V**.
   The badge says *YouTube detected* and the card appears with the thumbnail, title, channel and duration.
2. Choose **720p** (or **Audio · MP3**) and press **Enter** or **Download**.
   The row shows progress, speed and ETA, then **Open folder**.
3. Pause and resume a longer video. It continues from where it stopped.

## 1. Batch mode
1. Turn on **Batch mode** (top right). Close and reopen Grab: it is still on.
2. Paste these lines into the Links box:
   ```
   # test list
   https://youtu.be/jNQXAC9IVRw
   https://www.youtube.com/watch?v=jNQXAC9IVRw
   not a link
   https://www.youtube.com/watch?v=aqz-KE-bpKQ
   ```
   The counter shows **2 links · 1 duplicate · 1 invalid**. Line 3's number turns amber and line 4's red.
3. Press **Ctrl+Enter**. The header shows *Fetching 1 of 2…* and **Download all** stays grey with the
   note *Available when every link is fetched*.
4. When both rows are *Ready*, set **Quality for all = 1080p**. Videos without 1080p fall back to
   the next lower quality. The summary shows *2 videos · about … GB*.
5. Paste a playlist link and press Fetch all. It expands into one row per video.
6. Press **Download all (N)**. You land on the Queue page with every ticked video added.

## 2. Clipboard watcher
1. Make sure Settings → *Watch the clipboard for video links* is on.
   Turn on *Keep running in the tray when I close the window*, then close the window.
2. In your browser, copy a YouTube link. A popup appears bottom-right above the taskbar with
   *Link copied*, a site badge, the thumbnail and title (a placeholder shows first), a quality list
   and *Closes in 8 s*. Hovering the popup pauses the countdown.
3. Copy the same link again within 10 s. Nothing happens.
4. Copy normal text, or a link to an ordinary web page. Nothing happens.
5. Click **Pause watcher** (or tray menu → *Pause clipboard watcher*). Copying links does nothing
   until you resume it from the tray.
6. Turn Batch mode on, then copy a link. It goes straight into the batch list with an
   *Added to batch* notification (setting: *Add copied links to batch when Batch mode is on*).

## 3. Drag and drop
1. Drag the address-bar link (the padlock) from Chrome or Edge onto Grab. A dashed blue
   overlay says *Drop to add links · 1 video link found*. Drop it: the link is fetched in single mode.
2. Make a `links.txt` with 5 links and drag it onto Grab. The overlay says
   *links.txt · 5 video links found*. Dropping it switches Batch mode on, adds the links
   (without duplicates) and starts Fetch all.
3. Turn off Settings → *Accept dropped links and .txt files*. Drops are ignored.

## 4. Import and export (.txt)
1. In Batch mode, click the import icon and pick a UTF-8 `.txt` with one link per line (`#` lines are comments).
   Links are appended and duplicates removed.
2. After a Fetch all, click the export icon and choose **All links**, **Only ready** or **Only failed**.
   The default file name is `grab-batch-YYYY-MM-DD.txt` and it starts with `# Exported by Grab <date>`.

## 5. Schedule downloads
1. Single mode: fetch a video, click the **clock** next to Download, and turn on only **Stop at**
   for 2 minutes from now. The summary reads *Starts now. Anything not finished by … is paused and
   keeps its progress.* Download a long video. At the stop time it becomes **Paused by schedule**
   and keeps its .part file. **Resume** continues it.
2. Try a stop time before the start time. A red inline error appears and Save is disabled.
3. Batch mode: **When ▾ → Schedule…**, start in 2 minutes. In the Queue the rows show
   **Scheduled · 9:41 PM – 7:00 AM** in amber with a clock, plus **Start now** and **Edit schedule**.
   They start within a minute of the start time.
4. Quit Grab (tray → Quit) before a start time and reopen it after the start time. The download
   starts. If the stop time has passed too, it stays paused and a notification explains why.
5. Settings → Schedule → *Keep the PC awake*. While a scheduled download runs, Windows won't
   go to sleep (`powercfg /requests` lists Grab).

## 6. Resume after crash, restart or dropped connection
1. Start a large download and wait for about 20%. End `Grab.exe` in Task Manager (a crash).
   Start Grab again. The row has a blue **Resumed after restart** badge and continues from about 20%.
2. Start a download and turn Wi-Fi off. The row shows
   *Waiting for connection… retry 1/10 in 30 s*. Turn Wi-Fi back on and it continues from the partial file.
   With Wi-Fi off long enough, it becomes **Failed** with a **Retry** button, which also continues the partial file.
3. Settings → *Resume unfinished downloads when Grab starts* off: after a restart the unfinished
   downloads wait as *Paused* instead.

## 7. Skip what I already have
1. Download a video. Paste the same video as a different link (`youtu.be/…` vs `watch?v=…`) and
   click Download. The dialog *You already downloaded this* shows the thumbnail and
   *YouTube · 720p MP4 · 12 Dec 2026, 9:14 PM*. **No, skip** adds nothing and **Yes, download**
   downloads it again. Tick *Remember my choice* to set the Settings option.
2. Delete the downloaded file and try again. It still counts as downloaded (History keeps metadata only).
3. Batch mode: those rows are amber with *Already downloaded · 12 Dec*, unticked, and have **Download again**.
4. Settings → *When a link is already in History*: Ask me / Always skip / Always download.
   The card shows *N links in History* and has **Clear History** (asks first, keeps your files).

## 8. File names
1. Settings → File names: the default is `{channel} - {title} [{quality}]`. Click the token chips
   to insert at the cursor. The preview updates live for an MP4 and an MP3.
2. Download a video at 720p. The file is `Channel - Title [720p].mp4`, and MP3s are `… [audio].mp3`.
   The name is also shown under *Save to* on the Download page.
3. Download the same video twice. The second file is `… (1).mp4`. Titles containing `\ / : * ? " < > |`
   have those characters removed, and names are cut at 150 characters.
