<div align="center">
  <img src="web/mark.svg" width="64" height="64" alt="">
  <h1>ReplayCut</h1>
  <p><strong>Find highlights in long recordings and save clips while a stream is still live.</strong></p>
  <p>
    <a href="https://github.com/mdal-am/ReplayCut/releases/latest/download/ReplayCut.zip"><strong>Download for Windows x64</strong></a>
    &nbsp; · &nbsp; <a href="#run-from-source">Run from source</a>
    &nbsp; · &nbsp; <a href="docs/guide.md">User guide</a>
  </p>
</div>

![ReplayCut studio with video link, file upload and live stream controls](docs/studio.png)

ReplayCut runs in your browser and processes video on your computer. Paste a link, upload a recording or connect a live channel. The studio ranks potential highlights, shows why each moment scored well and lets you adjust the cut before exporting.

## Make your first clip

1. Download **[ReplayCut.zip](https://github.com/mdal-am/ReplayCut/releases/latest/download/ReplayCut.zip)** from the latest release. Choose **Extract All**, then double-click **Start ReplayCut.cmd** inside the extracted folder.
2. Open [the studio](http://127.0.0.1:8765/) if your browser doesn't open automatically. Keep the command window running while ReplayCut works.
3. Pick a source and choose your clip length, aspect ratio and caption style.

| Source | Accepts | Action |
| --- | --- | --- |
| Video link | A public YouTube video, Twitch VOD, Kick replay or supported platform clip | Generate clips |
| Upload file | A recording on your computer | Generate clips |
| Live stream | A live YouTube, Twitch or Kick channel, an HLS playlist or an RTMP(S) pull URL | Start monitoring |

Open **Clip library** to preview results. Trim the start or end, correct captions and adjust background music. Download the MP4 and optional SRT subtitles.

The default settings target **15–45 seconds** per clip. Choose **9:16** for Shorts, Reels and TikTok, **16:9** for landscape video or **1:1** for square posts. Subject tracking follows a face or movement. Full-frame mode keeps the entire source visible over a blurred background.

> [!TIP]
> For a live gaming stream, try **Fast** transcription and full-frame mode to keep the scoreboard visible. Increase the time before the highlight to keep more of the play that led to a reaction.

## How ReplayCut picks moments

| Signal | What the local engine looks for |
| --- | --- |
| Speech | Whisper timestamps dialogue. MobileBERT checks English passages for story, humor, surprise, debate and other cues. |
| Sound | YAMNet identifies laughter, applause and shouting. The engine also measures pauses, volume changes and shifts in music. |
| Picture | OpenCV samples movement, scene changes, faces and changes in expression. |
| Context | The scorer looks for a setup and response, ranks candidate clips and filters out overlapping picks. |

**Recordings** are processed in overlapping windows. ReplayCut saves progress so interrupted jobs can resume. The score estimates how engaging a moment might be. A quiet recording may yield few clips. Lower the minimum score to see more candidates.

**Live streams** go into a rolling buffer in four-second segments. After the buffer fills, ReplayCut checks for highlights about every 16 seconds. A separate encoder saves selected clips while capture continues. The buffer keeps the lead-up to a moment. Processing speed and connection quality affect when each clip appears.

## Run from source

The [Windows release](https://github.com/mdal-am/ReplayCut/releases/latest) includes Python, the dependencies, Node.js, FFmpeg and local models. Use the source checkout to inspect or change the app.

For Windows development, install Git, 64-bit Python 3.11 and Node.js 24. Run the following in PowerShell.

```powershell
git clone https://github.com/mdal-am/ReplayCut.git
cd ReplayCut
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py --open
```

You can also run **Start ReplayCut.cmd** from the checkout to set up the Python environment automatically. The source checkout downloads missing models on first use. Node.js supports YouTube extraction. ReplayCut uses FFmpeg from PATH or the executable supplied by `imageio-ffmpeg`.

To check the server, open [the studio](http://127.0.0.1:8765/) and look for **Studio online**. Press **Ctrl+C** in the terminal to stop it.

## Storage and privacy

ReplayCut uses `E:\POD` on Windows when the E drive is present. Otherwise it creates `studio-data` beside the launcher. Set `REPLAYCUT_DATA` before starting the server to use another folder.

| Path inside the data folder | Contents |
| --- | --- |
| `projects/` | Original recordings, live buffers and analysis checkpoints |
| `clips/` | Clip masters, exports, cover images and subtitles |
| `studio.sqlite3` | Project history, source references and clip metadata |

Local analysis keeps processing on your computer. The optional **Gemini multimodal** engine sends media windows to Google and requires your own API key. It may incur charges. Use footage you have permission to process. Platform restrictions can prevent some links from loading.

## Explore the code

| Component | Implementation |
| --- | --- |
| Browser studio | [HTML](web/index.html) · [CSS](web/studio.css) · [JavaScript](web/studio.js) |
| FastAPI server and job queue | [run.py](run.py) · [api.py](studio/api.py) · [worker.py](studio/worker.py) |
| Link imports and live capture | [media.py](studio/media.py) · [live.py](studio/live.py) |
| Model inference and ranking | [context.py](studio/context.py) · [detect.py](studio/detect.py) |
| Framing, captions and export | [render.py](studio/render.py) |
| Storage and private workspaces | [store.py](studio/store.py) · [workspace.py](studio/workspace.py) · [config.py](studio/config.py) |

See the [user guide](docs/guide.md) for model sources, GPU settings, recovery behavior and private workspaces. ReplayCut is designed for a single host. The default server listens on the local computer.
