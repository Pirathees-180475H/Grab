# CLAUDE.md

Grab is a Windows desktop app that downloads videos (MP4) or audio (MP3). Python 3.11+, PySide6 (Qt), yt-dlp, ffmpeg. The README covers what it does for users.

## Commands

Run these from the project folder:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File tools\get_ffmpeg.ps1   # about 100 MB, into bin\
.venv\Scripts\python main.py                                    # run
.\build.bat                                                     # build dist\Grab.exe
```

There are no automated tests or linter. Check changes by hand with the matching part of `docs/testing.md`, using short videos.

## How it fits together

`main.py` allows one running copy, then opens `ui/main_window.py`, which creates everything and connects the signals.

- **`core/`** has no windows or widgets, but uses Qt for signals, threads and timers. It must never import from `ui/`.
- **`ui/`** shows things and passes actions to `core/`.

The path of a download:

1. `downloader.FetchTask` reads the video's details on a thread pool. `fetch_info()` returns a plain dict with `kind` set to `video` or `playlist`.
2. `ui/enqueue.py` turns that into a job. It checks History and the queue for duplicates first, so always add jobs through `Enqueuer`.
3. `queue_manager.QueueManager` owns every `Job`, saves each state change, and starts up to `max_simultaneous` workers.
4. `downloader.DownloadWorker` (one thread per attempt) downloads, merges, checks the length, and runs `seekfix` if needed.
5. When it's done, the job is written to History.

Job states are `queued`, `scheduled`, `downloading`, `paused`, `done` and `failed`. `scheduler.py` moves jobs between them once a minute.

## Things to know before changing code

- **Never block the UI thread.** Network, yt-dlp and ffmpeg work belongs in a worker that reports back through signals.
- **`install_override_finder()` must run before anything imports `yt_dlp`.** It lets an updated yt-dlp in `%APPDATA%\Grab\ytdlp` replace the bundled one, also inside the `.exe`. Keep it at the top of `main.py`.
- **Fetches use a token.** Results whose token is no longer the current one are ignored, so a slow old fetch can't replace a newer one.
- **`out_base` is fixed once chosen.** Resuming depends on using the same output path again.
- **Chunked (HLS) downloads start over after a pause.** yt-dlp can't safely continue them with several chunks at once, and the file would stop at the pause point. Single-file downloads do continue from their `.part` file.
- **Expired links are not network errors.** On HTTP 403 the worker gets a fresh link, up to 3 times, separately from the user's retry setting.
- **Duplicates are matched by site and video id**, then by the link from `normalize_url()`. Changing that function affects links already in people's History.
- **History keeps details only.** A row stays when its file is deleted, and still counts as downloaded.
- **Closing the window quits by default.** It only hides to the tray when `close_to_tray` is on.
- **Colours come from `ui/theme.py`**, for both themes. Styles are chosen by object name and properties, so use `set_prop()` to change a state and refresh the style.

## Adding a setting

1. Add the field and its default to `Settings` in `core/settings.py`, and limit bad values in `normalized()`.
2. Add a row in `ui/settings_page.py`. `_switch("name")` is enough for an on/off setting.
3. Update the Settings table in the README.

Settings are saved in `grab.db` by name, so renaming a field resets it for existing users.

## Data

Everything is in `%APPDATA%\Grab\`. `grab.db` (SQLite) has the tables `settings`, `history` and `queue`. When testing, set `APPDATA` to a temporary folder first, so your real History and queue aren't touched.

If you change the tables, raise `SCHEMA_VERSION` in `core/history_db.py` and add a migration.

## Conventions

- Text in the app is short and plain. Errors go through `friendly_error()` in `core/utils.py`.
- `bin/`, `build/`, `dist/`, `*.spec` and `assets/app.ico` are generated, so don't commit them.
- Pictures in `docs/images/` use made-up videos. Never use a real History or real downloads.
- Describe the app as a multi-site downloader in docs and commit messages.
- When you change what the app does, update the README and `docs/testing.md` too.
