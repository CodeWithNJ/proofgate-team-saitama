# ProofGate demo video

`proofgate-demo.mp4` is a 1920x1080, 2 minute 26 second walkthrough, narrated by the `en-IN-NeerjaExpressiveNeural` voice (Indian English, female) and captured from the public deployment.

## Regenerate

Needs Google Chrome, `ffmpeg`/`ffprobe` on PATH and network access. The narration text in `narration.json` is sent to Microsoft's online text-to-speech service through `edge-tts`.

```powershell
python -m pip install -r docs/submission/video/requirements.txt
```

```powershell
python -m playwright install ffmpeg
```

```powershell
python docs/submission/video/record.py --url https://proofgate-team-saitama-nj-vercel.vercel.app
```

`--dry-run` rehearses with one screenshot per scene, `--audio-only` times the narration, `--capture-only` and `--mux-only` split recording from encoding.

The recorder stops if the API evidence or the on-screen verdicts differ from what the narration says (raw `BLOCKED`, 3 refund rows, 3 critical findings; protected `VERIFIED`, 1 refund row, 0 findings; one legitimate refund in each). Everything shown is a deterministic replay over synthetic data.
