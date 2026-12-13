"""Record the narrated ProofGate demo: text-to-speech, browser capture, then mux.

Narration is synthesised first so each scene can be paced to its own audio.
The recorder fails if the replay evidence does not match what the narration says.
"""

import argparse
import asyncio
import json
import subprocess
import tempfile
import time
from pathlib import Path

import edge_tts
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT, FPS = 1920, 1080, 25
ZOOM = 1.3
GAP = 0.35  # silence between scenes, seconds
REPO = "github.com/CodeWithNJ/proofgate-team-saitama"
LIVE = "proofgate-team-saitama-nj-vercel.vercel.app"

OVERLAY_JS = """
() => {
  if (document.getElementById('demo-cursor')) return;
  const style = document.createElement('style');
  style.textContent = `
    html { scroll-behavior: auto !important; }
    body { zoom: %ZOOM%; }
    nextjs-portal { display: none !important; }
    #demo-cursor { position: fixed; left: 0; top: 0; width: 26px; height: 26px; z-index: 2147483647;
      pointer-events: none; transform: translate(960px, 700px); }
    .demo-ripple { position: fixed; width: 18px; height: 18px; margin: -9px 0 0 -9px; border-radius: 50%;
      border: 3px solid #2563eb; z-index: 2147483646; pointer-events: none; animation: demo-ripple .6s ease-out forwards; }
    @keyframes demo-ripple { to { transform: scale(4.2); opacity: 0; } }
    #demo-caption { position: fixed; left: 50%; bottom: 36px; transform: translateX(-50%); z-index: 2147483645;
      max-width: 1500px; padding: 16px 30px; border-radius: 14px; background: rgba(12,18,32,.94); color: #fff;
      font: 600 30px/1.35 'Segoe UI', system-ui, sans-serif; text-align: center; white-space: nowrap;
      box-shadow: 0 12px 36px rgba(0,0,0,.28); opacity: 0; transition: opacity .25s; pointer-events: none; }
    #demo-focus { position: fixed; z-index: 2147483644; border: 4px solid #2563eb; border-radius: 14px;
      box-shadow: 0 0 0 7px rgba(37,99,235,.18); pointer-events: none; opacity: 0; transition: opacity .25s; }
    #demo-card { position: fixed; inset: 0; z-index: 2147483643; display: flex; flex-direction: column;
      align-items: center; justify-content: center; gap: 26px; background: #0c1220; color: #fff; text-align: center;
      font-family: 'Segoe UI', system-ui, sans-serif; opacity: 0; transition: opacity .5s; pointer-events: none; }
    #demo-card h1 { margin: 0; color: #fff !important; font-size: 104px; letter-spacing: -.04em; line-height: 1; }
    #demo-card h2 { margin: 0; font-size: 46px; font-weight: 500; color: #dbe4f5 !important; max-width: 1400px; }
    #demo-card p { margin: 0; font-size: 30px; color: #93a4c3; }
    #demo-card strong { color: #8ab4ff; font-weight: 600; }`;
  document.documentElement.appendChild(style);
  for (const id of ['demo-focus', 'demo-caption', 'demo-card']) {
    const node = document.createElement('div');
    node.id = id;
    document.documentElement.appendChild(node);
  }
  const cursor = document.createElement('div');
  cursor.id = 'demo-cursor';
  cursor.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M4 2l15 11-6.5 1.2L16 21l-3 1.4-3.4-6.8L4 20z" fill="#0c1220" stroke="#fff" stroke-width="1.6"/></svg>';
  document.documentElement.appendChild(cursor);
  addEventListener('mousemove', (e) => { cursor.style.transform = `translate(${e.clientX}px, ${e.clientY}px)`; }, true);
  addEventListener('mousedown', (e) => {
    const ripple = document.createElement('div');
    ripple.className = 'demo-ripple';
    ripple.style.left = e.clientX + 'px';
    ripple.style.top = e.clientY + 'px';
    document.documentElement.appendChild(ripple);
    setTimeout(() => ripple.remove(), 700);
  }, true);
}
""".replace("%ZOOM%", str(ZOOM))

# Animate inner scroll containers and then the window so the target lands `offset` px from the top.
SCROLL_JS = """
async (el, { offset, ms }) => {
  const animate = (get, set, to) => new Promise((done) => {
    const from = get(), start = performance.now();
    if (Math.abs(to - from) < 2) return done();
    const step = (now) => {
      const t = Math.min(1, (now - start) / ms);
      set(from + (to - from) * (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2));
      t < 1 ? requestAnimationFrame(step) : done();
    };
    requestAnimationFrame(step);
  });
  for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
    if (node.scrollHeight > node.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(node).overflowY)) {
      const delta = el.getBoundingClientRect().top - node.getBoundingClientRect().top - 40;
      await animate(() => node.scrollTop, (v) => { node.scrollTop = v; }, Math.max(0, node.scrollTop + delta));
    }
  }
  const max = document.documentElement.scrollHeight - innerHeight;
  const to = Math.max(0, Math.min(max, scrollY + el.getBoundingClientRect().top - offset));
  await animate(() => scrollY, (v) => scrollTo(0, v), to);
}
"""


def run(command):
    subprocess.run(command, check=True, capture_output=True)


def duration(path):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    )
    return float(probe.stdout.strip())


def synthesise(script, work):
    async def speak():
        for segment in script["segments"]:
            path = work / f"{segment['id']}.mp3"
            key = work / f"{segment['id']}.txt"
            stamp = "|".join([script["voice"], script["rate"], segment["speech"]])
            if path.exists() and key.exists() and key.read_text(encoding="utf-8") == stamp:
                continue
            await edge_tts.Communicate(segment["speech"], script["voice"], rate=script["rate"]).save(str(path))
            key.write_text(stamp, encoding="utf-8")

    asyncio.run(speak())
    lengths = {s["id"]: duration(work / f"{s['id']}.mp3") for s in script["segments"]}
    total = sum(lengths.values()) + GAP * len(lengths)
    print(f"Narration: {total:.1f}s across {len(lengths)} scenes")
    if total > 175:
        raise SystemExit("Narration is too long for a three minute video.")
    return lengths


class Stage:
    def __init__(self, page):
        self.page = page
        self.evidence = {}
        self.run_modes = {}
        self.mouse = (960, 700)
        page.on("response", self._capture)

    def _capture(self, response):
        url = response.url.split("?")[0]
        try:
            if response.request.method == "POST" and url.endswith("/runs") and response.ok:
                body = response.json()
                self.run_modes[body["run_id"]] = body["mode"]
            elif url.endswith("/evidence") and response.ok:
                body = response.json()
                self.evidence[self.run_modes.get(body["run_id"], body["run_id"])] = body
        except Exception as error:  # a navigation can discard a body; the assertion below reports it
            print("Could not read response:", type(error).__name__)

    def find(self, selector):
        locator = self.page.locator(selector).first
        return locator if locator.count() else None

    def testid(self, name):
        return self.page.get_by_test_id(name).first

    def scroll(self, locator, offset=110, ms=900):
        if locator is None:
            return
        self.focus(None)
        locator.evaluate(SCROLL_JS, {"offset": offset, "ms": ms})

    def top(self, ms=900):
        self.scroll(self.page.locator("body"), offset=0, ms=ms)

    def focus(self, locator, pad=8):
        box = locator.bounding_box() if locator is not None else None
        self.page.evaluate(
            """([box, pad]) => {
              const f = document.getElementById('demo-focus');
              if (!box) { f.style.opacity = 0; return; }
              const top = Math.max(6, box.y - pad), bottom = Math.min(innerHeight - 6, box.y + box.height + pad);
              Object.assign(f.style, { left: (box.x - pad) + 'px', top: top + 'px',
                width: (box.width + pad * 2) + 'px', height: Math.max(0, bottom - top) + 'px', opacity: 1 });
            }""",
            [box, pad],
        )

    def show(self, selector, offset=200):
        locator = self.find(selector)
        if locator is None:
            print("Missing on page:", selector)
            return
        self.scroll(locator, offset=offset)
        self.focus(locator)

    def move(self, x, y, steps=28):
        self.page.mouse.move(x, y, steps=steps)
        self.mouse = (x, y)

    def click(self, locator):
        self.focus(None)
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        self.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.page.wait_for_timeout(180)
        self.page.mouse.down()
        self.page.mouse.up()

    def caption(self, text):
        self.page.evaluate(
            """(text) => { const c = document.getElementById('demo-caption');
              c.textContent = text; c.style.opacity = text ? 1 : 0; }""",
            text,
        )

    def card(self, html):
        self.page.evaluate(
            """(html) => { const c = document.getElementById('demo-card');
              if (html) c.innerHTML = html; c.style.opacity = html ? 1 : 0; }""",
            html,
        )

    def flash(self):
        """A pure magenta frame used to align audio offsets with the captured video."""
        self.page.evaluate(
            """() => { const f = document.createElement('div'); f.id = 'demo-flash';
              f.style.cssText = 'position:fixed;inset:0;background:#ff00ff;z-index:2147483647';
              document.documentElement.appendChild(f); }"""
        )
        stamp = time.monotonic()
        self.page.wait_for_timeout(400)
        self.page.evaluate("() => document.getElementById('demo-flash').remove()")
        return stamp

    def wait_verdicts(self):
        for mode in ("raw", "protected"):
            self.page.wait_for_function(
                """(id) => { const n = document.querySelector(`[data-testid="${id}"]`);
                  return n && /blocked|verified|inconclusive/i.test(n.getAttribute('data-verdict') || ''); }""",
                arg=f"result-{mode}", timeout=90_000,
            )

    def assert_evidence(self):
        """Stop the take if the run does not show what the narration claims."""
        expected = {"raw": ("BLOCKED", 3, 3, 4_500_000), "protected": ("VERIFIED", 1, 0, 1_800_000)}
        for mode, (verdict, rows, findings, paise) in expected.items():
            shown = (self.testid(f"result-{mode}").get_attribute("data-verdict") or "").upper()
            evidence = self.evidence.get(mode)
            if evidence is None:
                raise SystemExit(f"No {mode} evidence was captured from the API.")
            refunds = evidence["after"]["tables"]["refunds"]
            critical = sum(v["severity"] == "critical" for v in evidence["violations"])
            actual = (evidence["verdict"], len(refunds), critical, sum(r["amount_paise"] for r in refunds))
            if actual != (verdict, rows, findings, paise) or shown != verdict:
                raise SystemExit(f"{mode} run differs from narration: api={actual} ui={shown}")
            if evidence["successful_legitimate_operations"] != 1:
                raise SystemExit(f"{mode} run did not complete the legitimate refund.")
        print("Evidence matches narration.")


def scene_title(s, at):
    s.card(
        "<h1>ProofGate</h1><h2>Does your AI agent pay twice when the network drops?</h2>"
        "<p>Team Saitama · Rack It Up 2026 · Developer Tools &amp; Infrastructure</p>"
    )


def scene_problem(s, at):
    s.card("")
    at(0.45)
    s.move(700, 420, steps=45)


def scene_scenario(s, at):
    s.show("#scenario", offset=130)


def scene_run(s, at):
    s.focus(None)
    button = s.testid("run-both")
    s.scroll(button, offset=420)
    at(0.12)
    s.click(button)
    s.wait_verdicts()
    s.assert_evidence()
    at(0.6)
    s.show("#results", offset=100)


def scene_raw_result(s, at):
    s.scroll(s.find("#results"), offset=90)
    s.focus(s.testid("result-raw"))


def scene_raw_timeline(s, at):
    s.focus(None)
    s.scroll(s.find("#timeline"), offset=90)
    s.click(s.testid("view-raw"))
    at(0.22)
    s.show('#timeline [data-kind="step"]:has-text("O2")', offset=300)
    at(0.48)
    s.show('#timeline [data-kind="fault"]', offset=300)
    at(0.76)
    repeat = s.page.locator('#timeline [data-kind="message"]').filter(has_text="Ek baar")
    if repeat.count():
        s.scroll(repeat.first, offset=230)
        s.focus(repeat.first)


def scene_raw_ledger(s, at):
    s.focus(None)
    s.scroll(s.find("#ledger"), offset=90)
    s.click(s.testid("ledger-diff"))
    at(0.35)
    s.focus(s.find("#ledger"), pad=4)


def scene_protected_block(s, at):
    s.focus(None)
    s.scroll(s.find("#timeline"), offset=90)
    s.click(s.testid("view-protected"))
    at(0.3)
    s.show('#timeline [data-kind="blocked"]', offset=300)


def scene_protected_reconcile(s, at):
    s.show('#timeline [data-kind="fault"]', offset=260)
    at(0.55)
    s.show('#timeline [data-kind="reconciliation"]', offset=300)


def scene_protected_dedupe(s, at):
    s.show('#timeline [data-kind="deduplicated"]', offset=300)


def scene_protected_ledger(s, at):
    s.focus(None)
    s.scroll(s.find("#ledger"), offset=90)
    s.click(s.testid("ledger-after"))
    at(0.2)
    s.focus(s.find("#ledger"), pad=4)


def scene_compare(s, at):
    s.scroll(s.find("#results"), offset=110)
    s.focus(s.find("#results"), pad=4)


def scene_how(s, at):
    s.focus(None)
    s.scroll(s.find("#how-it-works"), offset=150, ms=1200)


def scene_end(s, at):
    s.focus(None)
    at(0.04)
    s.card(
        "<h1>ProofGate</h1><h2>Synthetic data · deterministic replay · one FinTech scenario today</h2>"
        f"<p>Live demo: <strong>{LIVE}</strong></p><p>Code: <strong>{REPO}</strong></p><p>Team Saitama</p>"
    )


SCENES = {name[len("scene_"):]: fn for name, fn in list(globals().items()) if name.startswith("scene_")}


def record(url, script, lengths, work, shots=None):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_dir=str(work / "raw"),
            record_video_size={"width": WIDTH, "height": HEIGHT},
            color_scheme="light",
        )
        page = context.new_page()
        stage = Stage(page)
        page.goto(url, wait_until="domcontentloaded", timeout=90_000)
        page.wait_for_function(
            """() => document.querySelector('[data-testid="api-status"]')?.getAttribute('data-status') === 'online'""",
            timeout=120_000,
        )
        page.evaluate(OVERLAY_JS)
        page.mouse.move(*stage.mouse)
        scene_title(stage, None)
        page.wait_for_timeout(900)

        start_flash = stage.flash()
        offsets = {}
        for segment in script["segments"]:
            name, length = segment["id"], lengths[segment["id"]]
            began = time.monotonic()
            offsets[name] = began - start_flash

            def at(fraction, began=began, length=length):
                remaining = began + fraction * length - time.monotonic()
                if remaining > 0:
                    page.wait_for_timeout(remaining * 1000)

            stage.caption(segment["caption"])
            SCENES[name](stage, at)
            if shots:
                page.wait_for_timeout(400)
                page.screenshot(path=str(shots / f"{len(offsets):02d}-{name}.png"))
            over = time.monotonic() - began - length
            if over > 0.5:
                print(f"Scene {name} ran {over:.1f}s past its narration")
            at(1 + GAP / length)
            print(f"  {name}: at {offsets[name]:.1f}s")
        page.wait_for_timeout(900)
        end_flash = stage.flash()
        page.wait_for_timeout(300)
        video = page.video
        context.close()
        path = Path(video.path())
        browser.close()
    return path, offsets, end_flash - start_flash


def flash_times(video):
    """Return the video timestamps where each magenta marker begins and ends."""
    pixels = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps={FPS},scale=1:1", "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True,
    ).stdout
    spans = []
    for index in range(len(pixels) // 3):
        r, g, b = pixels[index * 3: index * 3 + 3]
        if r > 200 and g < 70 and b > 200:
            if spans and index == spans[-1][1] + 1:
                spans[-1][1] = index
            else:
                spans.append([index, index])
    if len(spans) < 2:
        raise SystemExit(f"Alignment markers not found in the capture ({len(spans)}).")
    return [(a / FPS, (b + 1) / FPS) for a, b in (spans[0], spans[-1])]


def mux(video, offsets, wall_span, script, work, out):
    (start, start_end), (end, _) = flash_times(video)
    scale = (end - start) / wall_span
    print(f"Capture clock ratio: {scale:.4f}")
    if not 0.9 < scale < 1.1:
        raise SystemExit("The capture clock drifted too far from wall time.")
    trim = start_end + 0.05
    length = end - trim - 0.05
    command = ["ffmpeg", "-y", "-v", "error", "-ss", f"{trim:.3f}", "-t", f"{length:.3f}", "-i", str(video)]
    chains, labels = [], []
    for index, segment in enumerate(script["segments"], 1):
        command += ["-i", str(work / f"{segment['id']}.mp3")]
        delay = max(0, int((start + offsets[segment["id"]] * scale - trim) * 1000))
        chains.append(f"[{index}:a]aresample=48000,adelay={delay}:all=1[a{index}]")
        labels.append(f"[a{index}]")
    chains.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"aresample=48000,apad,atrim=0:{length:.3f}[audio]"
    )
    command += [
        "-filter_complex", ";".join(chains), "-map", "0:v", "-map", "[audio]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", str(out),
    ]
    run(command)
    total = duration(out)
    print(f"Wrote {out} ({total:.1f}s, {out.stat().st_size / 1e6:.1f} MB)")
    if total >= 180:
        raise SystemExit("The video exceeds the three minute limit.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:3000", help="Running ProofGate frontend")
    parser.add_argument("--out", type=Path, default=HERE / "proofgate-demo.mp4")
    parser.add_argument("--work", type=Path, default=Path(tempfile.gettempdir()) / "proofgate-demo")
    parser.add_argument("--audio-only", action="store_true", help="Only synthesise and time the narration")
    parser.add_argument("--dry-run", action="store_true",
                        help="Rehearse quickly and save one screenshot per scene instead of a video")
    parser.add_argument("--capture-only", action="store_true", help="Capture the take without encoding")
    parser.add_argument("--mux-only", action="store_true", help="Re-encode the last captured take")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    script = json.loads((HERE / "narration.json").read_text(encoding="utf-8"))
    lengths = synthesise(script, args.work)
    if args.audio_only:
        for name, length in lengths.items():
            print(f"  {name}: {length:.1f}s")
        return
    if args.dry_run:
        shots = args.work / "shots"
        shots.mkdir(exist_ok=True)
        record(args.url, script, {name: 2.0 for name in lengths}, args.work, shots)
        print("Screenshots:", shots)
        return
    take = args.work / "take.json"
    if not args.mux_only:
        video, offsets, wall_span = record(args.url, script, lengths, args.work)
        take.write_text(json.dumps([str(video), offsets, wall_span]), encoding="utf-8")
        if args.capture_only:
            return
    video, offsets, wall_span = json.loads(take.read_text(encoding="utf-8"))
    video = Path(video)
    mux(video, offsets, wall_span, script, args.work, args.out.resolve())


if __name__ == "__main__":
    main()
