# ReplayCut user guide

[Back to the project](../README.md) · [Windows download](https://github.com/mdal-am/ReplayCut/releases/latest/download/ReplayCut.zip)

## Run the source checkout on Windows

1. Clone the repository or extract the source archive. Use a writable folder with room for the source videos and rendered clips.
2. Double-click **Start ReplayCut.cmd**. The first run installs Python packages in a local virtual environment. Allow several minutes. ReplayCut opens [the studio](http://127.0.0.1:8765/) in your browser.
3. Keep the command window running and the computer awake. After the upload or link submission completes you can close the browser. Reopen the studio to see progress and saved clips. Press Ctrl+C in the command window to stop the service.

If you open **web/index.html** directly, it checks for ReplayCut on port 8765 and opens the running studio. If you see **Start the clipping studio**, go up one folder from **web** and double-click **Start ReplayCut.cmd**. The dashboard shows **Studio online** when connected.

This build was tested with 64-bit Python 3.11 and Node.js 24 on Windows. The launcher uses Python 3.11 from the Windows launcher when available, otherwise the Python on PATH. Python 3.11 or newer is required. The app uses FFmpeg from PATH or the bundled imageio-ffmpeg binary. YouTube extraction uses Node.js and the yt-dlp JavaScript helpers. [yt-dlp setup](https://github.com/yt-dlp/yt-dlp/wiki/EJS)

## Get clips

| Source | How to use it |
| --- | --- |
| Video link | Paste an individual public HTTPS YouTube video, Twitch VOD, Kick replay or platform clip. Choose **Generate clips**. |
| Upload file | Drop a recording into the upload area. The server writes it to disk in chunks. The upload ceiling is 50 GB, subject to free space. |
| Live stream | Paste a live YouTube broadcast or channel live URL, Twitch or Kick channel, direct HTTP(S) HLS playlist ending in .m3u8, or readable RTMP(S) pull URL. Choose **Start monitoring**. |

Use accessible sources you have permission to process. Subscription, login, region, DRM, or provider restrictions can prevent imports. For a browser-only recording you can upload the file directly. A stream source must be live when the worker connects.

**Clip settings** controls length, score, categories, framing, subtitle styles and export approval. Save a template to reuse settings in this browser. Try **Fast** for live speech on a CPU. The default recording length is 15–45 seconds with a minimum score of 60 and a limit of eight. **Top picks** raises the threshold to at least 72 and caps selection at three per recording or one per live analysis window. The live clip limit applies to each window so capture continues throughout a long broadcast.

The score is an estimate of engagement potential. A short or quiet source can yield a single clip or none. For a broader selection lower the minimum score and submit a new project. Click a project to follow processing or stop it. A live preview shows a periodically refreshed frame. The **Clip library** sorts by score, date or individual engagement signals. Open a clip to see source times, selection reasons, keywords and transcript. **Edit clip** re-renders from the saved master. Caption lines keep their timing. Blank a line to remove it. Trim positions are relative to the original highlight. A later expansion of the trim cannot restore caption lines removed in an earlier edit.

**Background music** accepts MP3, M4A, WAV or AAC files up to 50 MB. Choose a level and render the mix. **Review first** requires explicit approval for each new MP4 revision before download. Exported video uses H.264 with AAC if audio is present. The sizes are 720 × 1280, 1280 × 720 and 960 × 960. The SRT download contains the speech cues when available.

## Analysis and data

The source checkout downloads models on first use and caches them locally. The Windows release includes the models. The first inference can take longer. Whisper supplies timed multilingual speech. MobileBERT checks English dialogue against descriptions of events. YAMNet recognizes sounds such as laughter, applause and shouting. OpenCV samples motion, detects faces and checks for expression changes. The local scorer combines these with speech patterns, pauses and scene changes. Its titles and descriptions use transcript excerpts. Face tracking estimates the active subject from face position and mouth movement, then falls back to the center of motion. Full-frame blur preserves the entire gameplay view.

Gemini is optional. Enter your own key under **Engine settings** and choose **Gemini multimodal** in **Clip settings**. This sends compressed video and audio windows to Google for scene interpretation, selection, captions and metadata. It can incur API charges. Keys entered in the browser are held in server memory per workspace and expire on restart. A deployment can also set GEMINI_API_KEY and REPLAYCUT_GEMINI_MODEL. A provider failure is shown in the project. [Gemini video input](https://ai.google.dev/gemini-api/docs/video-understanding)

Local model sources include [Whisper Base](https://huggingface.co/Systran/faster-whisper-base), [Whisper Tiny](https://huggingface.co/Systran/faster-whisper-tiny), [MobileBERT](https://huggingface.co/Xenova/mobilebert-uncased-mnli), [YAMNet](https://huggingface.co/audiomagic/yamnet-onnx), [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and [facial expression recognition](https://github.com/opencv/opencv_zoo/tree/main/models/facial_expression_recognition). Set REPLAYCUT_MODEL to an existing faster-whisper model directory to override the speed selector. CPU inference is the default. REPLAYCUT_DEVICE=cuda selects GPU transcription on a machine with compatible NVIDIA libraries.

## Processing and recovery

FastAPI serves the dashboard and the job API. The SQLite database persists the queue, project state and clip metadata. Two recording workers and two live workers run independently in one server process. The browser checks for updates every few seconds. The server skips library transfers when the stored data is unchanged.

- Recordings use overlapping analysis windows so the scorer can consider context across a cut. Completed windows are checkpointed. A restart requeues unfinished recordings. Retrying reuses those checkpoints and previously published clip IDs.
- Each live worker resolves the source, captures four-second segments and analyzes the rolling buffer about every 16 seconds once enough context is available. Pre-event and post-event times are bounded by available footage and the chosen maximum. A separate encoder saves selected moments as capture continues. Normal stream end triggers a final pass. Clicking **Stop** ends analysis and preserves finished clips.
- The capture worker retries interrupted connections up to three times in a row. Analysis lag, provider response time and machine speed affect when clips appear. A backlog of 150 segments or low disk space stops capture with an error. Failed or interrupted live sessions retain buffered material on disk. **Reconnect monitor** starts a new capture at the current live position.
- On Windows with an E drive, the source checkout stores original videos and live buffers in **E:\POD\projects**, clip masters and exports in **E:\POD\clips**, and local models in **E:\POD\models**. The project database is **E:\POD\studio.sqlite3**. On other systems, the default folder is studio-data inside the project. The Windows release uses the models shipped with the app. Set REPLAYCUT_DATA before launching to select another data directory. The browser's download settings control where extra copies from **Download MP4** go. Source URLs may contain access tokens. Keep the directory private. **Delete project** removes that project's saved media and clips. Download important exports first.

## Private service configuration

The default local mode serves one studio on 127.0.0.1. For a private installation, run the following PowerShell commands from the installed app folder after the first setup. Each account command creates a random password and stores its hash. Save the displayed password before closing the terminal. Create additional accounts with different names. Restart the service after modifying the account file.

```powershell
& '.\.venv\Scripts\python.exe' accounts.py editor
$env:REPLAYCUT_ACCOUNTS = (Resolve-Path '.\accounts.json').Path
& '.\.venv\Scripts\python.exe' run.py
```

Each account has its own project and clip library. Server resources and disk capacity are shared. Direct stream hosts in private mode must be enabled by the operator with the comma-separated REPLAYCUT_STREAM_HOSTS setting. The public video platform adapters are built in. For an internal HTTPS reverse proxy, set REPLAYCUT_HOST to the exact external hostname and forward the original Host and Authorization headers to the loopback listener. Keep one server process per data directory. Local browser templates stay with that browser profile.

This package targets a single host. A public, multi-server service would still need infrastructure for tenant resource limits, isolated media workers, managed storage and backups, monitoring and load validation.
