#!/usr/bin/env python3
"""Render one MP3 per Spanish phrase with ElevenLabs, into spanish/audio/<id>.mp3.

  build_audio.py --list-voices              voices on the account (Spanish / Castilian ones first) to pick from
  build_audio.py --preview [--voice ID]     three test clips (a question, a long sentence, a line with a name) into spanish/audio/preview/
  build_audio.py [--voice ID] [--match REGEX] [--ids es-001,es-033] [--force] [--version N] [--workers 2]

The key comes from ELEVENLABS_API_KEY, else the same file the localmusic app uses
($ROAMFM_SECRETS_DIR or ~/.config/roamfm/secrets/elevenlabs_key, see localmusic/scripts/save_elevenlabs_key.sh).
It needs the "Text to speech" permission, and "Voices: read" for --list-voices. The key never goes into the repo or
the page: the browser only ever fetches the finished MP3s.

The voice and model live in spanish/phrases/tts_config.json (same shape as localmusic/data/tts_config.json);
--voice overrides the voice for one run. Only the Spanish column is narrated; a phrase's optional "narration" field in
data.json is what the voice reads instead (e.g. "GTA seis", or a pause after "Me llamo…"), the display text is untouched.
Clips that already exist are skipped unless --force. --version N writes <id>-vN.mp3 and points data.json's audioUrl at it,
so browsers and caches pick up a replaced recording. Re-render a few lines after listening with --match "Beau|Daisy|Gyllenhaal|Kendrick".
"""
import argparse, concurrent.futures as cf, json, os, pathlib, re, ssl, sys, time, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA = HERE / "data.json"
CONFIG = HERE / "tts_config.json"
AUDIO = ROOT / "spanish" / "audio"
API = "https://api.elevenlabs.io/v1"

PREVIEW_IDS = ["es-009", "es-100", "es-037"]   # a question, the longest sentence, a proper name


def api_key():
    k = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if k:
        return k
    d = pathlib.Path(os.environ.get("ROAMFM_SECRETS_DIR") or pathlib.Path.home() / ".config" / "roamfm" / "secrets")
    for f in (d / "elevenlabs_key", ROOT.parent / "localmusic" / "data" / "elevenlabs_key"):
        if f.exists():
            return f.read_text(encoding="utf-8").strip()
    sys.exit("No ElevenLabs key: set ELEVENLABS_API_KEY or save one with localmusic/scripts/save_elevenlabs_key.sh")


def config():
    try:
        return json.load(open(CONFIG, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ctx():
    """TLS context: SSL_CERT_FILE wins (corporate proxies), then certifi, then the system store."""
    cafile = os.environ.get("SSL_CERT_FILE")
    if not cafile:
        try:
            import certifi
            cafile = certifi.where()
        except ImportError:
            cafile = None
    return ssl.create_default_context(cafile=cafile)


def call(path, body=None, accept="application/json", timeout=90):
    headers = {"xi-api-key": api_key(), "Accept": accept}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(API + path, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code} from {path}: {detail}") from None


def list_voices():
    voices = json.loads(call("/voices"))["voices"]
    def rank(v):
        l = {k: str(x).lower() for k, x in (v.get("labels") or {}).items()}
        txt = " ".join(l.values()) + " " + (v.get("description") or "").lower() + " " + v["name"].lower()
        return (0 if "castilian" in txt or "spain" in txt or "peninsular" in txt else 1 if "spanish" in txt or l.get("language") == "es" else 2, v["name"])
    for v in sorted(voices, key=rank):
        l = v.get("labels") or {}
        print(f"{v['voice_id']}  {v['name']:<22} {l.get('language','?'):<4} {l.get('accent','?'):<14} {l.get('gender','?'):<8} {v.get('category','')}")
    print("\nPut the id you want in spanish/phrases/tts_config.json as elevenlabs_voice, or pass --voice ID.")


def narration_text(p):
    return p.get("narration") or p["spanish"]


def render(p, voice, cfg, out):
    body = {"text": narration_text(p), "model_id": cfg.get("elevenlabs_model") or "eleven_multilingual_v2",
            "language_code": "es",
            "voice_settings": cfg.get("elevenlabs_settings") or {"stability": 0.5, "similarity_boost": 0.75}}
    if body["model_id"] == "eleven_v3":
        body.pop("language_code", None)   # v3 detects the language itself and rejects the field
    fmt = cfg.get("elevenlabs_format") or "mp3_44100_128"
    audio = call(f"/text-to-speech/{voice}?output_format={fmt}", body, accept="audio/mpeg", timeout=120)
    if len(audio) < 1000:
        raise RuntimeError("empty audio")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    tmp.write_bytes(audio)
    tmp.replace(out)
    return len(audio)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list-voices", action="store_true")
    ap.add_argument("--preview", action="store_true", help="render three test clips into spanish/audio/preview/")
    ap.add_argument("--voice", help="ElevenLabs voice id (overrides tts_config.json)")
    ap.add_argument("--match", help="only phrases whose Spanish or narration matches this regex")
    ap.add_argument("--ids", help="comma-separated phrase ids, e.g. es-002,es-033")
    ap.add_argument("--force", action="store_true", help="re-render clips that already exist")
    ap.add_argument("--version", type=int, help="write <id>-vN.mp3 and point data.json at it")
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()

    if a.list_voices:
        list_voices()
        return
    cfg = config()
    voice = a.voice or cfg.get("elevenlabs_voice")
    if not voice:
        sys.exit("No voice chosen. Run with --list-voices, then put the id in spanish/phrases/tts_config.json or pass --voice ID.")

    data = json.load(open(DATA, encoding="utf-8"))
    phrases = data["phrases"]
    if a.preview:
        todo = [p for p in phrases if p["id"] in PREVIEW_IDS]
        for p in todo:
            out = AUDIO / "preview" / f"{p['id']}.mp3"
            n = render(p, voice, cfg, out)
            print(f"{p['id']}  {n//1024} KB  {narration_text(p)}  -> {out.relative_to(ROOT)}")
        print("Listen to these, then run the full set when the voice sounds right.")
        return

    if a.ids:
        want = set(a.ids.split(","))
        todo = [p for p in phrases if p["id"] in want]
    elif a.match:
        rx = re.compile(a.match, re.I)
        todo = [p for p in phrases if rx.search(p["spanish"]) or rx.search(p.get("narration", ""))]
    else:
        todo = phrases

    jobs = []
    for p in todo:
        name = f"{p['id']}-v{a.version}.mp3" if a.version else f"{p['id']}.mp3"
        out = AUDIO / name
        rel = f"spanish/audio/{name}"
        if out.exists() and not a.force and not a.version:
            continue
        jobs.append((p, out, rel))
    chars = sum(len(narration_text(p)) for p, _, _ in jobs)
    print(f"{len(jobs)} of {len(todo)} phrases to render with voice {voice} ({chars} characters)")
    if not jobs:
        return
    failed, done, t0 = [], [0], time.time()
    def one(job):
        p, out, rel = job
        for attempt in range(4):
            try:
                render(p, voice, cfg, out)
                p["audioUrl"] = rel
                break
            except Exception as e:
                if attempt == 3:
                    failed.append((p["id"], str(e)[:120]))
                else:
                    time.sleep(2 ** attempt * 2)
        done[0] += 1
        if done[0] % 10 == 0:
            print(f"{done[0]}/{len(jobs)} rendered, {time.time()-t0:.0f}s", flush=True)
    with cf.ThreadPoolExecutor(max(1, a.workers)) as ex:
        list(ex.map(one, jobs))
    # Record versioned filenames so the page fetches the new clip.
    json.dump(data, open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(DATA, "a", encoding="utf-8").write("\n")
    print(f"done: {len(jobs) - len(failed)} of {len(jobs)} clips in {time.time()-t0:.0f}s")
    for pid, err in failed:
        print("  failed:", pid, "|", err)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
