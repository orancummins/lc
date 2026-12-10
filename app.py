"""School Study App — Python server (stdlib only).

Run:  python3 app.py
Then open http://localhost:2009
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import mimetypes
import os
import ssl
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

try:
    from gtts import gTTS as _gTTS
    _TTS_AVAILABLE = True
except ImportError:
    _TTS_AVAILABLE = False

STATIC_BASE = os.path.dirname(os.path.abspath(__file__))

PORT = 2009

# Load verb data from course/topic folders
with open(os.path.join(STATIC_BASE, "irish", "verbs", "data.json"), encoding="utf-8") as _f:
    VERBS = json.load(_f)

with open(os.path.join(STATIC_BASE, "spanish", "verbs", "data.json"), encoding="utf-8") as _f:
    SPANISH_VERBS = json.load(_f)

# Spanish "Frases": 100 phrases in ten topics. Audio is one MP3 per phrase under spanish/audio/
# (made by spanish/phrases/build_audio.py). A phrase whose clip is missing gets audioUrl None and the
# browser falls back to the /tts endpoint, so the page works before the recordings exist.
with open(os.path.join(STATIC_BASE, "spanish", "phrases", "data.json"), encoding="utf-8") as _f:
    SPANISH_PHRASES = json.load(_f)


def _spanish_phrases_payload() -> dict:
    phrases = []
    for p in SPANISH_PHRASES["phrases"]:
        rec = dict(p)
        url = rec.get("audioUrl")
        if not url or not os.path.isfile(os.path.join(STATIC_BASE, *url.split("/"))):
            rec["audioUrl"] = None
        phrases.append(rec)
    return {"topics": SPANISH_PHRASES["topics"], "phrases": phrases}


def _load_micro_images() -> list[str]:
  folder = os.path.join(STATIC_BASE, "biology", "micro")
  if not os.path.isdir(folder):
    return []
  allowed = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
  return sorted(
    name for name in os.listdir(folder)
    if os.path.splitext(name)[1].lower() in allowed
  )


BIOLOGY_MICRO_IMAGES = _load_micro_images()

# Changes on every deploy (code or verb data), so open tabs can tell they are stale.
def _build_id() -> str:
    h = hashlib.sha1()
    for rel in ("app.py", "irish/verbs/data.json", "spanish/verbs/data.json", "spanish/phrases/data.json", "irish/wotd/words.json"):
        with open(os.path.join(STATIC_BASE, rel), "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:12]


BUILD_ID = _build_id()

# Irish "Focal an Lae": one word unlocks per day (Irish time). Only unlocked words are
# sent to the browser, and the data file itself is never served.
with open(os.path.join(STATIC_BASE, "irish", "wotd", "words.json"), encoding="utf-8") as _f:
    IRISH_WOTD = json.load(_f)
WOTD_START = date(2026, 11, 22)  # day 1 = word 1
IRISH_TZ = ZoneInfo("Europe/Dublin")


def _wotd_day() -> int:
    """Days since WOTD_START in Irish time (0 on the first day)."""
    return (datetime.now(IRISH_TZ).date() - WOTD_START).days


def _wotd_payload() -> dict:
    now = datetime.now(IRISH_TZ)
    day = (now.date() - WOTD_START).days
    total = len(IRISH_WOTD)
    unlocked = max(0, min(day + 1, total))
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), IRISH_TZ)
    return {
        "total": total,
        "unlocked": unlocked,
        "today": (day % total) if day >= 0 else -1,
        "startDate": WOTD_START.isoformat(),
        "secondsToNext": int((midnight - now).total_seconds()),
        "words": [dict(w, n=i + 1) for i, w in enumerate(IRISH_WOTD[:unlocked])],
    }


def _page_build() -> str:
    """Build ID plus the day, so open tabs also reload when a new word unlocks."""
    return f"{BUILD_ID}.{_wotd_day()}"


def _load_past_papers() -> dict:
    """Scan each subject's pastpapers/ folder and return {SubjectName: [paths]}."""
    subjects_map = {
        "English": "english",
        "Irish": "irish",
        "Maths": "maths",
        "DCG": "dcg",
        "Art": "art",
        "Spanish": "spanish",
        "Biology": "biology",
    }
    allowed = {".pdf", ".mp3", ".wav", ".ogg", ".m4a"}
    result = {}
    for label, folder_name in subjects_map.items():
        folder = os.path.join(STATIC_BASE, folder_name, "pastpapers")
        if not os.path.isdir(folder):
            result[label] = []
            continue
        result[label] = sorted(
            f"{folder_name}/pastpapers/{name}"
            for name in os.listdir(folder)
            if os.path.splitext(name)[1].lower() in allowed
        )
    return result


PAST_PAPERS = _load_past_papers()

SUBJECTS = ["English", "Irish", "Maths", "DCG", "Art", "Spanish", "Biology"]

INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate" />
<title>Study — Léann</title>
<style>
  :root{
    --bg:#f6f7fb;
    --bg-2:#eef1f8;
    --ink:#0f172a;
    --muted:#64748b;
    --card:#ffffff;
    --line:#e6e8ef;
    --brand:#4f46e5;
    --brand-2:#7c3aed;
    --past:#0ea5e9;     /* slide right -> past */
    --future:#10b981;   /* slide left  -> future */
    --shadow:0 10px 30px rgba(15,23,42,.08), 0 2px 8px rgba(15,23,42,.04);
    --radius:18px;
  }
  *{box-sizing:border-box}
  html,body{margin:0;padding:0}
  body{
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif;
    color:var(--ink);
    background:
      radial-gradient(1200px 600px at 10% -10%, #e9e7ff 0%, transparent 60%),
      radial-gradient(900px 500px at 110% 10%, #dcfce7 0%, transparent 55%),
      var(--bg);
    min-height:100vh;
    -webkit-font-smoothing:antialiased;
  }
  header{
    position:sticky;top:0;z-index:10;
    backdrop-filter:saturate(140%) blur(10px);
    background:rgba(246,247,251,.75);
    border-bottom:1px solid var(--line);
  }
  .wrap{max-width:1100px;margin:0 auto;padding:18px 20px}
  .brand{display:flex;align-items:center;gap:12px}
  .brand .logo{
    width:36px;height:36px;border-radius:10px;
    background:linear-gradient(135deg,var(--brand),var(--brand-2));
    display:grid;place-items:center;color:#fff;font-weight:700;
    box-shadow:var(--shadow);
  }
  .brand h1{font-size:18px;margin:0;letter-spacing:.2px}
  .brand small{color:var(--muted)}
  nav.tabs{
    display:flex;gap:6px;overflow-x:auto;padding:10px 16px 14px;
    scrollbar-width:none;-webkit-overflow-scrolling:touch;
  }
  nav.tabs::-webkit-scrollbar{display:none}
  .tab{
    flex:0 0 auto;
    padding:11px 16px;border-radius:999px;border:1px solid var(--line);
    background:#fff;color:var(--ink);font-weight:600;font-size:14px;
    cursor:pointer;transition:.2s ease;min-height:44px;
    -webkit-tap-highlight-color:transparent;
  }
  .tab:hover{transform:translateY(-1px)}
  .tab.active{
    background:linear-gradient(135deg,var(--brand),var(--brand-2));
    color:#fff;border-color:transparent;box-shadow:var(--shadow);
  }
  main{padding:8px 16px 80px}
  .hero{
    max-width:1100px;margin:14px auto 18px;
    display:flex;align-items:flex-end;justify-content:space-between;gap:12px;flex-wrap:wrap;
  }
  .hero h2{margin:0;font-size:26px;letter-spacing:-.2px}
  .hero p{margin:4px 0 0;color:var(--muted);font-size:14px}
  .hint{
    font-size:13px;color:var(--muted);background:#fff;border:1px solid var(--line);
    padding:8px 14px;border-radius:999px;box-shadow:var(--shadow);
    display:none;
  }
  .hint.visible{display:inline-block}
  .hint b{color:var(--past)}
  .hint i{color:var(--future);font-style:normal}
  .grid{
    max-width:1100px;margin:0 auto;
    display:grid;gap:16px;
    grid-template-columns:repeat(auto-fill,minmax(240px,1fr));
  }
  .stage{
    position:relative;height:250px;border-radius:var(--radius);
    overflow:hidden;
    background:linear-gradient(180deg,#fafbff,#eef1f8);
    border:1px solid var(--line);
    touch-action:pan-y;
  }
  /* Reveal layers behind the card */
  .reveal{
    position:absolute;inset:0;display:flex;align-items:center;
    padding:18px 22px;font-weight:700;color:#fff;letter-spacing:.3px;
    opacity:0;transition:opacity .15s ease;pointer-events:none;
    font-size:14px;text-transform:uppercase;
  }
  .reveal.past{justify-content:flex-start;background:linear-gradient(90deg,var(--past),#38bdf8)}
  .reveal.future{justify-content:flex-end;background:linear-gradient(270deg,var(--future),#34d399)}
  .reveal .badge{
    background:rgba(255,255,255,.2);padding:6px 10px;border-radius:999px;
    border:1px solid rgba(255,255,255,.35);
  }
  .card{
    position:absolute;inset:0;
    background:var(--card);border-radius:var(--radius);
    box-shadow:var(--shadow);
    padding:18px;
    display:flex;flex-direction:column;gap:10px;
    cursor:grab;user-select:none;touch-action:pan-y;
    transition:transform .35s cubic-bezier(.2,.8,.2,1), box-shadow .2s;
    will-change:transform;
  }
  .card.dragging{transition:none;cursor:grabbing}
  .card .top{display:flex;align-items:center;justify-content:space-between}
  .verb{font-size:13px;color:var(--muted);font-weight:600;letter-spacing:.2px}
  .verb b{color:var(--ink)}
  .num{
    font-size:11px;color:var(--muted);background:var(--bg-2);
    padding:3px 8px;border-radius:999px;
  }
  .icon{font-size:54px;line-height:1;margin:4px 0 2px}
  .sentence{font-size:18px;font-weight:600;line-height:1.35;min-height:50px}
  .tense{
    margin-top:auto;display:flex;align-items:center;gap:8px;
    font-size:12px;color:var(--muted);
  }
  .pill{
    padding:4px 10px;border-radius:999px;font-weight:700;font-size:11px;
    text-transform:uppercase;letter-spacing:.4px;
    background:var(--bg-2);color:var(--ink);
  }
  .pill.past{background:rgba(14,165,233,.12);color:#0369a1}
  .pill.future{background:rgba(16,185,129,.12);color:#047857}
  .arrows{margin-left:auto;color:#cbd5e1;font-size:12px}
  .card-actions{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:2px}
  .reset-btn{
    display:inline-flex;align-items:center;justify-content:center;
    border:1px solid #c7d2fe;border-radius:999px;padding:6px 10px;
    background:#eef2ff;color:#312e81;font-size:11px;font-weight:900;
    cursor:pointer;-webkit-tap-highlight-color:transparent;
    opacity:.85;box-shadow:0 1px 2px rgba(15,23,42,.08);
  }
  .reset-btn.active{opacity:1;background:#e0e7ff;border-color:#a5b4fc}
  .reset-btn:disabled{cursor:default;opacity:.78}
  .placeholder{
    max-width:1100px;margin:40px auto;text-align:center;color:var(--muted);
    background:#fff;border:1px dashed var(--line);border-radius:var(--radius);
    padding:60px 24px;
  }
  .placeholder h3{margin:0 0 6px;color:var(--ink)}
  @media (max-width:520px){
    .hero{flex-direction:column;align-items:flex-start;gap:8px}
    .hero h2{font-size:20px}
    .stage{height:250px}
    .icon{font-size:50px}
    .sentence{font-size:15px}
    .hint{font-size:12px;padding:7px 12px}
    .modal-body{max-height:72vh}
    .modal-hero{flex-wrap:wrap;gap:14px;padding:18px}
    .maths-wrap{gap:22px}
    .qa-qtext{font-size:14px}
    .qa-ans{padding:6px 14px 16px 14px}
    .shelf{gap:20px}
    .book-wrap{width:140px}
    .book-cover{width:140px;height:192px}
  }
  @media (hover:none){
    .tab:hover{transform:none}
    .book-wrap:hover .book-cover{transform:none;box-shadow:4px 6px 20px rgba(15,23,42,.18),-3px 0 0 #c4b5fd inset}
  }  /* ── English purple/violet theme ──────────────────── */
  body.english .tab.active{
    background:linear-gradient(135deg,#7c3aed,#6d28d9);
    box-shadow:0 0 0 3px rgba(124,58,237,.18),var(--shadow);
  }
  /* Bookshelf */
  .shelf{
    max-width:1100px;margin:0 auto;
    display:flex;flex-wrap:wrap;gap:28px;
  }
  .book-wrap{
    display:flex;flex-direction:column;align-items:center;gap:10px;
    cursor:pointer;width:160px;
  }
  .book-wrap:hover .book-cover{transform:translateY(-6px) scale(1.03);box-shadow:0 20px 48px rgba(124,58,237,.22);}
  .book-cover{
    width:160px;height:220px;border-radius:8px;
    object-fit:cover;display:block;
    box-shadow:4px 6px 20px rgba(15,23,42,.18), -3px 0 0 #c4b5fd inset;
    transition:transform .3s ease,box-shadow .3s ease;
  }
  .book-label{
    font-size:13px;font-weight:700;color:var(--ink);text-align:center;line-height:1.3;
  }
  .book-label small{display:block;font-weight:400;color:var(--muted);font-size:11px;margin-top:2px}
  /* Modal reader */
  .modal-bg{
    position:fixed;inset:0;z-index:100;
    background:rgba(15,23,42,.55);
    backdrop-filter:blur(6px);
    display:flex;align-items:flex-start;justify-content:center;
    padding:24px 16px 40px;
    overflow-y:auto;
    opacity:0;pointer-events:none;
    transition:opacity .25s ease;
  }
  .modal-bg.open{opacity:1;pointer-events:auto;}
  .modal{
    background:#fff;border-radius:20px;
    box-shadow:0 30px 80px rgba(15,23,42,.25);
    width:100%;max-width:740px;
    overflow:hidden;
    transform:translateY(20px);
    transition:transform .28s cubic-bezier(.2,.8,.2,1);
  }
  .modal-bg.open .modal{transform:translateY(0);}
  .modal-hero{
    display:flex;gap:22px;align-items:flex-end;
    padding:28px 28px 22px;
    background:linear-gradient(135deg,#ede9fe,#f5f3ff);
    border-bottom:1px solid #e9d5ff;
  }
  .modal-cover{
    width:90px;height:124px;object-fit:cover;
    border-radius:6px;box-shadow:3px 4px 14px rgba(124,58,237,.25);
    flex-shrink:0;
  }
  .modal-meta h2{margin:0 0 4px;font-size:20px;color:#3b0764}
  .modal-meta p{margin:0;color:#7e22ce;font-size:13px;font-weight:600}
  .modal-close{
    margin-left:auto;align-self:flex-start;
    background:rgba(124,58,237,.12);border:none;border-radius:999px;
    color:#6d28d9;font-size:20px;line-height:1;
    width:36px;height:36px;cursor:pointer;
    display:grid;place-items:center;
    transition:background .2s;
  }
  .modal-close:hover{background:rgba(124,58,237,.22);}
  .modal-body{
    padding:26px 28px 32px;
    max-height:68vh;overflow-y:auto;
    font-size:15px;line-height:1.7;color:var(--ink);
  }
  .modal-body::-webkit-scrollbar{width:4px}
  .modal-body::-webkit-scrollbar-thumb{background:#c4b5fd;border-radius:4px}
  .notes-section{margin:0 0 22px}
  .notes-h1{
    font-size:19px;font-weight:800;color:#3b0764;
    margin:28px 0 10px;padding-bottom:6px;
    border-bottom:2px solid #e9d5ff;
  }
  .notes-h1:first-child{margin-top:0}
  .notes-h2{font-size:15px;font-weight:700;color:#6d28d9;margin:16px 0 6px}
  .notes-p{margin:0 0 8px}
  .notes-ul{margin:0 0 10px;padding-left:20px}
  .notes-ul li{margin:2px 0}
  .exam-tip{
    background:linear-gradient(135deg,#fdf4ff,#f5f3ff);
    border-left:3px solid #a855f7;
    padding:10px 14px;border-radius:0 8px 8px 0;
    margin:10px 0 14px;font-size:13px;font-weight:600;color:#581c87;
  }
  .exam-tip::before{content:'📝 Exam Point: ';font-weight:800}
  .quote-block{
    background:#fdf4ff;border:1px solid #e9d5ff;
    border-radius:10px;padding:12px 16px;margin:10px 0;
    font-style:italic;color:#4c1d95;font-size:14px;
  }  /* ── Spanish orange theme ────────────────────────── */
  body.spanish .tab.active{
    background:linear-gradient(135deg,#f97316,#ea580c);
    box-shadow:0 0 0 3px rgba(249,115,22,.18),var(--shadow);
  }
  body.spanish .stage{
    border-color:rgba(249,115,22,.28);
    box-shadow:0 0 0 1px rgba(249,115,22,.12),0 8px 28px rgba(249,115,22,.12);
  }
  body.spanish .card{background:linear-gradient(160deg,#ffffff 60%,#fff7ed)}
  body.spanish .pill{background:rgba(249,115,22,.1);color:#c2410c}
  body.spanish .pill.past{background:rgba(14,165,233,.12);color:#0369a1}
  body.spanish .pill.future{background:rgba(16,185,129,.12);color:#047857}
  /* ── Irish word of the day (Focal an Lae) ─────────── */
  .wd-wrap{max-width:900px;margin:0 auto;display:grid;gap:18px}
  .wd-top{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
  .wd-date{font-weight:800;color:#065f46;font-size:15px}
  .wd-pills{display:flex;gap:8px;flex-wrap:wrap}
  .wd-pill{background:#fff;border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:13px;font-weight:700;color:#334155}
  .wd-hero{
    border-radius:26px;overflow:hidden;background:#fff;box-shadow:0 18px 50px rgba(15,23,42,.14);
    display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);
  }
  .wd-visual{
    position:relative;min-height:340px;display:grid;place-items:center;overflow:hidden;
    background:linear-gradient(140deg,var(--g1),var(--g2));
  }
  .wd-visual::before,.wd-visual::after{
    content:'';position:absolute;border-radius:50%;background:rgba(255,255,255,.18);
  }
  .wd-visual::before{width:260px;height:260px;top:-80px;left:-70px}
  .wd-visual::after{width:180px;height:180px;bottom:-60px;right:-40px}
  .wd-emoji{
    position:relative;z-index:1;font-size:clamp(84px,14vw,128px);line-height:1.1;text-align:center;
    filter:drop-shadow(0 10px 18px rgba(0,0,0,.18));animation:wdPop .5s cubic-bezier(.2,1.4,.4,1);
    padding:0 12px;word-break:break-word;
  }
  @keyframes wdPop{from{transform:scale(.6);opacity:0}to{transform:none;opacity:1}}
  .wd-badge{
    position:absolute;z-index:1;top:16px;left:16px;background:rgba(255,255,255,.92);color:#0f172a;
    border-radius:999px;padding:6px 12px;font-size:12px;font-weight:900;letter-spacing:.3px;
  }
  .wd-body{padding:26px 26px 22px;display:flex;flex-direction:column;gap:12px}
  .wd-label{font-size:12px;font-weight:900;color:#059669;text-transform:uppercase;letter-spacing:.6px}
  .wd-wordrow{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
  .wd-word{margin:0;font-size:clamp(34px,6vw,48px);line-height:1.05;font-weight:900;color:#0f172a}
  .wd-pos{font-size:13px;color:var(--muted);font-weight:700}
  .wd-en{font-size:20px;font-weight:800;color:#065f46}
  .wd-say{
    border:none;border-radius:999px;width:42px;height:42px;font-size:18px;cursor:pointer;flex-shrink:0;
    background:#d1fae5;-webkit-tap-highlight-color:transparent;
  }
  .wd-say.loading{opacity:.5}
  .wd-sentence{
    background:#f8fafc;border-radius:16px;padding:14px 16px;display:flex;gap:12px;align-items:flex-start;
  }
  .wd-sentence .wd-ga{flex:1;font-size:19px;font-weight:700;line-height:1.45;color:#0f172a}
  .wd-sentence .wd-ga b{background:linear-gradient(transparent 55%,rgba(16,185,129,.35) 55%);color:#065f46}
  .wd-reveal{
    align-self:flex-start;border:1px dashed #6ee7b7;background:#fff;color:#047857;border-radius:999px;
    padding:8px 14px;font-weight:800;font-size:13px;cursor:pointer;
  }
  .wd-trans{font-size:15px;color:#475569;font-style:italic;display:none}
  .wd-trans.show{display:block;animation:wdPop .3s ease}
  .wd-tip{font-size:14px;color:#334155;background:#ecfdf5;border-left:4px solid #10b981;border-radius:0 10px 10px 0;padding:9px 12px}
  .wd-nav{display:flex;justify-content:space-between;gap:10px;margin-top:auto}
  .wd-nav button{
    border:1px solid var(--line);background:#fff;border-radius:999px;padding:8px 14px;font-weight:800;font-size:13px;cursor:pointer;color:#334155;
  }
  .wd-nav button:disabled{opacity:.35;cursor:default}
  .wd-col-head{display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin:4px 0 8px}
  .wd-col-head h4{margin:0;font-size:18px}
  .wd-col-head span{font-size:13px;color:var(--muted);font-weight:700}
  .wd-bar{height:10px;background:#e2e8f0;border-radius:999px;overflow:hidden;margin-bottom:14px}
  .wd-bar div{height:100%;background:linear-gradient(90deg,#10b981,#06b6d4);border-radius:999px}
  .wd-grid{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(96px,1fr))}
  .wd-tile{
    border:none;border-radius:16px;padding:10px 6px;min-height:92px;cursor:pointer;color:#fff;
    background:linear-gradient(140deg,var(--g1),var(--g2));display:flex;flex-direction:column;
    align-items:center;justify-content:center;gap:4px;font-weight:800;font-size:12px;text-align:center;
    box-shadow:0 4px 12px rgba(15,23,42,.1);transition:transform .15s;-webkit-tap-highlight-color:transparent;
  }
  .wd-tile:hover{transform:translateY(-2px)}
  .wd-tile .t-emoji{font-size:28px;line-height:1}
  .wd-tile.sel{outline:3px solid #0f172a;outline-offset:2px}
  .wd-tile.locked{background:#f1f5f9;color:#94a3b8;cursor:default;box-shadow:none;border:1px dashed #cbd5e1}
  .wd-tile.locked:hover{transform:none}
  @media (max-width:700px){
    .wd-hero{grid-template-columns:1fr}
    .wd-visual{min-height:230px}
    .wd-body{padding:20px 18px 18px}
    .wd-sentence .wd-ga{font-size:17px}
  }
  /* ── Spanish reading vocab practice ───────────────── */
  .sv-wrap{max-width:900px;margin:0 auto;display:grid;gap:18px}
  .sv-modes{display:flex;gap:8px;flex-wrap:wrap}
  .sv-mode{
    border:1px solid #fed7aa;background:#fff;color:#9a3412;border-radius:999px;
    padding:9px 16px;font-weight:700;font-size:14px;cursor:pointer;
    -webkit-tap-highlight-color:transparent;
  }
  .sv-mode.active{background:linear-gradient(135deg,#f97316,#ea580c);color:#fff;border-color:transparent}
  .sv-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}
  .sv-legend{display:flex;gap:8px;flex-wrap:wrap}
  .sv-chip{
    display:inline-flex;align-items:center;gap:4px;border-radius:999px;padding:4px 10px;
    font-size:12px;font-weight:800;white-space:nowrap;border:2px solid transparent;
  }
  .sv-chip-btn{cursor:pointer;font-size:13px;padding:6px 12px;background:#fff;color:var(--ink);border-color:var(--line)}
  .sv-chip-btn.on{border-color:var(--c,#0f172a)}
  .sv-hintline{background:#fff;border-left:4px solid;border-radius:0 10px 10px 0;padding:8px 12px;font-size:14px;font-weight:600;margin-top:10px}
  .sv-howto{color:var(--muted);font-size:13px;margin:12px 0 10px}
  .sv-scene{font-size:34px;line-height:1.2;letter-spacing:2px}
  .sv-scene.sm{font-size:20px}
  .sv-card{
    position:relative;min-height:190px;background:linear-gradient(170deg,#fff 55%,var(--cbg));
    border:1px solid var(--line);border-top:6px solid var(--c);border-radius:16px;box-shadow:var(--shadow);
    padding:16px;cursor:pointer;
    -webkit-tap-highlight-color:transparent;user-select:none;transition:transform .15s;
  }
  .sv-card:hover{transform:translateY(-3px)}
  .sv-front,.sv-back{display:flex;flex-direction:column;gap:8px;align-items:flex-start}
  .sv-back{display:none}
  .sv-card.flipped .sv-front{display:none}
  .sv-card.flipped .sv-back{display:flex;animation:svFlip .25s ease}
  @keyframes svFlip{from{transform:rotateY(90deg);opacity:.3}to{transform:none;opacity:1}}
  .sv-card .sv-es{font-size:26px;font-weight:900;color:var(--c)}
  .sv-card .sv-en{font-size:19px;font-weight:800;color:#0f172a}
  .sv-ex{font-size:14px;color:#334155;line-height:1.5}
  .sv-ex b,.sv-feedback b{color:inherit;background:rgba(249,115,22,.18);border-radius:4px;padding:0 3px}
  .sv-ex i{color:var(--muted)}
  .sv-tip{font-size:13px;color:#475569;background:#f8fafc;border-radius:8px;padding:6px 9px;margin-top:6px}
  .sv-say{
    position:absolute;top:10px;right:10px;border:none;background:rgba(249,115,22,.1);
    border-radius:999px;width:34px;height:34px;cursor:pointer;font-size:16px;
  }
  .sv-quiz{
    background:#fff;border:1px solid #fed7aa;border-radius:18px;box-shadow:var(--shadow);
    padding:22px;display:grid;gap:14px;
  }
  .sv-progress{height:8px;background:#ffedd5;border-radius:999px;overflow:hidden}
  .sv-progress > div{height:100%;background:linear-gradient(90deg,#f97316,#ea580c);transition:width .25s}
  .sv-meta{display:flex;justify-content:space-between;font-size:13px;color:var(--muted);font-weight:700}
  .sv-prompt-label{font-size:13px;color:#c2410c;font-weight:800;text-transform:uppercase;letter-spacing:.4px}
  .sv-prompt{font-size:26px;font-weight:800;color:#0f172a;line-height:1.35}
  .sv-prompt .gap{display:inline-block;min-width:90px;border-bottom:3px solid #f97316;color:#ea580c}
  .sv-opts{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}
  .sv-qhead{display:flex;gap:16px;align-items:center}
  .sv-qhead .sv-scene{
    font-size:38px;background:#fff7ed;border-radius:16px;padding:10px 14px;flex-shrink:0;
  }
  .sv-key{
    display:inline-grid;place-items:center;width:24px;height:24px;border-radius:7px;
    background:#ffedd5;color:#c2410c;font-size:12px;margin-right:10px;
  }
  .sv-missed-row{display:flex;gap:10px;align-items:center;border-left:4px solid;padding:4px 10px;margin:6px 0;background:#f8fafc;border-radius:0 8px 8px 0}
  .sv-feedback{border-left:5px solid}
  .sv-opt{
    display:flex;align-items:center;text-align:left;border:2px solid var(--line);background:#fff;border-radius:14px;
    padding:14px 16px;font-size:16px;font-weight:700;color:var(--ink);cursor:pointer;
    -webkit-tap-highlight-color:transparent;
  }
  .sv-opt:hover:not(:disabled){border-color:#fdba74}
  .sv-opt.right{border-color:#10b981;background:#ecfdf5;color:#065f46}
  .sv-opt.wrong{border-color:#ef4444;background:#fef2f2;color:#991b1b}
  .sv-opt:disabled{cursor:default}
  .sv-feedback{border-radius:12px;padding:12px 14px;font-size:14px;line-height:1.55}
  .sv-feedback.ok{background:#ecfdf5;color:#065f46}
  .sv-feedback.bad{background:#fef2f2;color:#991b1b}
  .sv-feedback i{color:#475569}
  .sv-actions{display:flex;gap:10px;flex-wrap:wrap}
  .sv-btn{
    border:none;border-radius:999px;padding:11px 20px;font-weight:800;font-size:14px;cursor:pointer;
    background:linear-gradient(135deg,#f97316,#ea580c);color:#fff;
  }
  .sv-btn.ghost{background:#fff;color:#9a3412;border:1px solid #fed7aa}
  .sv-score{font-size:40px;font-weight:900;color:#ea580c}
  .sv-missed{margin-top:6px}
  @media (max-width:560px){ .sv-prompt{font-size:21px} .sv-quiz{padding:16px} .sv-qhead{flex-direction:column;align-items:flex-start;gap:10px} .sv-qhead .sv-scene{font-size:28px;padding:8px 10px} }
  /* ── Spanish phrases (Frases) ─────────────────────── */
  .sp-wrap{max-width:760px;margin:0 auto;display:grid;gap:16px}
  .sp-top{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
  .sp-topic-name{font-weight:800;color:#9a3412;font-size:15px}
  .sp-topic-name span{color:var(--muted);font-weight:600}
  .sp-pill{background:#fff;border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:13px;font-weight:700;color:#334155}
  .sp-continue{
    display:flex;align-items:center;gap:14px;width:100%;text-align:left;cursor:pointer;
    border:none;border-radius:18px;padding:16px 18px;color:#fff;
    background:linear-gradient(135deg,#f97316,#ea580c);box-shadow:0 12px 30px rgba(249,115,22,.28);
  }
  .sp-continue .big{font-size:17px;font-weight:900}
  .sp-continue .small{font-size:13px;opacity:.9}
  .sp-continue .go{margin-left:auto;font-size:22px;font-weight:900}
  .sp-bar{height:10px;background:#ffedd5;border-radius:999px;overflow:hidden}
  .sp-bar div{height:100%;background:linear-gradient(90deg,#fb923c,#ea580c);border-radius:999px;transition:width .4s ease}
  .sp-overall{display:flex;justify-content:space-between;font-size:13px;color:var(--muted);font-weight:700}
  .sp-topics{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px}
  .sp-topic{
    text-align:left;background:#fff;border:1px solid var(--line);border-radius:16px;padding:14px 16px;cursor:pointer;
    display:grid;grid-template-columns:44px 1fr;gap:4px 12px;align-items:center;box-shadow:var(--shadow);
    transition:transform .15s ease,box-shadow .15s ease;color:var(--ink);font:inherit;
  }
  .sp-topic:hover{transform:translateY(-2px);box-shadow:0 14px 34px rgba(15,23,42,.12)}
  .sp-topic .ic{font-size:30px;grid-row:span 3;text-align:center}
  .sp-topic .n{font-size:12px;font-weight:800;color:#ea580c;letter-spacing:.04em}
  .sp-topic .t{font-size:16px;font-weight:800}
  .sp-topic .e{font-size:13px;color:var(--muted)}
  .sp-topic .mini{grid-column:2;display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);font-weight:700;margin-top:4px}
  .sp-topic .mini .sp-bar{flex:1;height:6px}
  .sp-topic.done .n{color:#047857}
  .sp-dots{display:flex;gap:6px;justify-content:center;flex-wrap:wrap}
  .sp-dot{width:12px;height:12px;border-radius:50%;border:2px solid #fdba74;background:#fff;padding:0;cursor:pointer}
  .sp-dot.heard{background:#fdba74}
  .sp-dot.said{background:#f97316;border-color:#f97316}
  .sp-dot.cur{box-shadow:0 0 0 3px rgba(249,115,22,.3);transform:scale(1.2)}
  .sp-card{
    background:linear-gradient(160deg,#fff 60%,#fff7ed);border-radius:26px;padding:26px 22px;display:grid;gap:18px;
    box-shadow:0 18px 50px rgba(249,115,22,.16);border:1px solid rgba(249,115,22,.18);
  }
  .sp-pos{font-size:13px;font-weight:800;color:#ea580c;letter-spacing:.06em;text-transform:uppercase}
  .sp-es{font-size:28px;font-weight:900;line-height:1.3;color:#0f172a;margin:0;transition:filter .3s ease}
  .sp-es.hidden-text{filter:blur(9px);user-select:none}
  .sp-es b{background:linear-gradient(transparent 60%,rgba(251,146,60,.4) 60%)}
  .sp-reveal-es{justify-self:start;border:1px dashed #fdba74;background:#fff;color:#c2410c;border-radius:999px;padding:7px 14px;font-weight:800;font-size:13px;cursor:pointer}
  .sp-actions{display:grid;grid-template-columns:1fr 1fr;gap:10px}
  .sp-play,.sp-toggle,.sp-mic,.sp-nav button,.sp-btn{
    border:none;border-radius:16px;padding:14px 16px;font-weight:800;font-size:15px;cursor:pointer;font-family:inherit;
    display:flex;align-items:center;justify-content:center;gap:8px;min-height:50px;
  }
  .sp-play{background:linear-gradient(135deg,#f97316,#ea580c);color:#fff;box-shadow:0 10px 24px rgba(249,115,22,.3)}
  .sp-play.playing{background:linear-gradient(135deg,#fb923c,#f97316);animation:spPulse 1.2s ease infinite}
  .sp-play.loading{opacity:.75}
  .sp-play.failed{background:#fee2e2;color:#991b1b;box-shadow:none}
  @keyframes spPulse{0%,100%{box-shadow:0 10px 24px rgba(249,115,22,.3)}50%{box-shadow:0 0 0 10px rgba(249,115,22,.12)}}
  .sp-toggle{background:#fff;color:#9a3412;border:1px solid #fed7aa}
  .sp-toggle[aria-expanded="true"]{background:#fff7ed}
  .sp-en{font-size:19px;color:#334155;line-height:1.45;margin:0;padding:12px 16px;background:#fff;border-left:4px solid #fdba74;border-radius:0 12px 12px 0;animation:wdPop .25s ease}
  .sp-en[hidden]{display:none}
  .sp-status{font-size:13px;color:#991b1b;font-weight:700;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
  .sp-status button{border:1px solid #fecaca;background:#fff;color:#991b1b;border-radius:999px;padding:6px 12px;font-weight:800;cursor:pointer;font-size:13px}
  .sp-turn{border-top:1px dashed #fed7aa;padding-top:16px;display:grid;gap:10px}
  .sp-turn h4{margin:0;font-size:14px;color:#9a3412;display:flex;align-items:center;gap:8px}
  .sp-turn p{margin:0;font-size:14px;color:#475569}
  .sp-mic{background:#0f172a;color:#fff}
  .sp-mic.listening{background:#dc2626;animation:spPulse 1s ease infinite}
  .sp-mic:disabled{opacity:.5;cursor:default}
  .sp-result{font-size:15px;line-height:1.5;padding:12px 14px;border-radius:12px;background:#fff;border:1px solid var(--line)}
  .sp-result.good{background:#ecfdf5;border-color:#a7f3d0}
  .sp-result.ok{background:#fffbeb;border-color:#fde68a}
  .sp-result.bad{background:#fef2f2;border-color:#fecaca}
  .sp-result .w{padding:1px 4px;border-radius:5px}
  .sp-result .w.hit{background:#bbf7d0;color:#065f46}
  .sp-result .w.miss{background:#fecaca;color:#991b1b;text-decoration:line-through}
  .sp-result .heard{color:#475569;font-style:italic;display:block;margin-top:4px}
  .sp-nav{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:4px}
  .sp-nav button{background:#fff;color:#334155;border:1px solid var(--line)}
  .sp-nav button.primary{background:#0f172a;color:#fff;border-color:#0f172a}
  .sp-nav button:disabled{opacity:.35;cursor:default}
  .sp-btn{background:linear-gradient(135deg,#f97316,#ea580c);color:#fff}
  .sp-btn.ghost{background:#fff;color:#9a3412;border:1px solid #fed7aa}
  .sp-end{text-align:center;display:grid;gap:14px;justify-items:center}
  .sp-end .trophy{font-size:56px;line-height:1}
  .sp-end h3{margin:0;font-size:26px;color:#9a3412}
  .sp-end .stats{display:flex;gap:10px;flex-wrap:wrap;justify-content:center}
  .sp-oral{text-align:left;width:100%;background:#fff;border:1px solid #fed7aa;border-radius:16px;padding:16px;display:grid;gap:10px}
  .sp-oral h4{margin:0;font-size:15px;color:#9a3412}
  .sp-oral p{margin:0;font-size:15px;line-height:1.5;color:#334155}
  .sp-oral i{color:#c2410c;font-style:italic;font-weight:700}
  .sp-end .sp-actions{width:100%;grid-template-columns:1fr 1fr}
  .sp-end .sp-actions .full{grid-column:span 2}
  .sp-kbd{font-size:12px;color:var(--muted);text-align:center}
  .sp-wrap button:focus-visible,.sp-topic:focus-visible{outline:3px solid #0ea5e9;outline-offset:2px}
  @media (max-width:560px){
    .sp-card{padding:20px 16px;border-radius:20px}
    .sp-es{font-size:24px}
    .sp-en{font-size:17px}
    .sp-actions{grid-template-columns:1fr}
    .sp-kbd{display:none}
  }
  /* ── Maths teal theme ─────────────────────────────── */
  body.maths .tab.active{
    background:linear-gradient(135deg,#0d9488,#059669);
    box-shadow:0 0 0 3px rgba(13,148,136,.18),var(--shadow);
  }
  .maths-wrap{max-width:1100px;margin:0 auto;display:flex;flex-direction:column;gap:32px}
  .maths-section-title{font-size:22px;font-weight:800;color:#134e4a;margin:0 0 4px}
  .maths-section-sub{color:var(--muted);margin:0 0 18px;font-size:14px}
  .concept-list{display:flex;flex-direction:column;gap:8px}
  .concept-item{border:1px solid #99f6e4;border-radius:14px;background:#fff;overflow:hidden}
  .concept-hdr{
    display:flex;align-items:center;gap:12px;padding:14px 18px;cursor:pointer;
    font-weight:700;font-size:15px;color:#0f766e;list-style:none;user-select:none;
  }
  .concept-hdr::-webkit-details-marker{display:none}
  .concept-hdr .c-icon{
    width:36px;height:36px;border-radius:10px;flex-shrink:0;font-size:18px;
    background:linear-gradient(135deg,#ccfbf1,#99f6e4);display:grid;place-items:center;
  }
  .concept-hdr .c-chevron{margin-left:auto;color:#5eead4;transition:transform .22s;font-size:18px}
  details[open] .concept-hdr .c-chevron{transform:rotate(90deg)}
  .concept-body{
    padding:4px 18px 18px 66px;font-size:14px;line-height:1.7;color:var(--ink);
    border-top:1px solid #f0fdfa;
  }
  .formula{
    background:linear-gradient(135deg,#f0fdfa,#ccfbf1);border:1px solid #99f6e4;
    border-radius:10px;padding:10px 16px;margin:10px 0;
    font-family:ui-monospace,monospace;font-size:14px;color:#0f766e;font-weight:600;
  }
  .concept-body ul{margin:8px 0;padding-left:18px}
  .concept-body li{margin:3px 0}
  .qa-list{display:flex;flex-direction:column;gap:14px}
  .qa-card{background:#fff;border:1px solid var(--line);border-radius:14px;overflow:hidden;box-shadow:var(--shadow)}
  .qa-q{padding:16px 20px;cursor:pointer;display:flex;align-items:flex-start;gap:14px;user-select:none}
  .qa-q:hover{background:#f8fafc}
  .qa-num{
    flex-shrink:0;width:28px;height:28px;border-radius:999px;margin-top:2px;
    background:linear-gradient(135deg,#0d9488,#059669);color:#fff;
    font-weight:800;font-size:13px;display:grid;place-items:center;
  }
  .qa-qtext{flex:1;font-size:15px;font-weight:600;line-height:1.5}
  .qa-subtext{font-size:12px;color:var(--muted);font-weight:500;margin-top:3px}
  .qa-toggle{
    flex-shrink:0;border:none;background:none;color:#0d9488;
    font-size:24px;cursor:pointer;line-height:1;padding:0;margin-top:-2px;
    transition:transform .22s ease;
  }
  .qa-toggle.open{transform:rotate(45deg)}
  .qa-ans{
    display:none;padding:6px 20px 18px 62px;
    border-top:1px solid #f0fdfa;font-size:14px;line-height:1.7;
  }
  .qa-ans.open{display:block}
  .qa-ans p{margin:8px 0}
  .qa-ans .step{
    background:#f0fdfa;border-left:3px solid #0d9488;
    padding:8px 12px;border-radius:0 8px 8px 0;margin:6px 0;
  }
  .qa-ans .step b,.qa-ans .step strong{color:#0f766e}
  .qa-ans .answer{
    background:linear-gradient(135deg,#0d9488,#059669);
    color:#fff;border-radius:10px;padding:10px 16px;margin-top:12px;font-weight:700;
  }
  /* ── Biology micro page ───────────────────────────── */
  .bio-wrap{max-width:1100px;margin:0 auto;display:grid;gap:18px}
  .bio-banner{
    background:linear-gradient(135deg,#ecfeff,#f0fdf4);
    border:1px solid #bae6fd;border-radius:14px;padding:16px 18px;
  }
  .bio-banner h3{margin:0 0 4px;color:#134e4a;font-size:20px}
  .bio-banner p{margin:0;color:#0f766e;font-size:14px}
  .bio-note-card{
    background:#fff;border:1px solid var(--line);border-radius:14px;
    box-shadow:var(--shadow);padding:14px 16px;
  }
  .bio-note-card h4{margin:0 0 8px;color:#0f172a;font-size:16px}
  .bio-note-line{margin:0 0 6px;color:#334155;font-size:14px;line-height:1.6}
  .bio-tip{
    margin:10px 0 0;background:#ecfeff;border-left:3px solid #0891b2;
    color:#0f766e;padding:8px 10px;border-radius:0 8px 8px 0;font-size:13px;font-weight:700;
  }
  .bio-section{
    display:grid;grid-template-columns:minmax(0,1.35fr) minmax(220px,.9fr);
    gap:14px;align-items:stretch;
  }
  .bio-section--textonly{
    grid-template-columns:1fr;
  }
  .bio-media{
    margin:0;background:#fff;border:1px solid var(--line);border-radius:14px;
    overflow:hidden;box-shadow:var(--shadow);display:flex;flex-direction:column;
  }
  .bio-media img{display:block;width:100%;height:100%;min-height:220px;object-fit:cover}
  .bio-media figcaption{padding:8px 10px;font-size:12px;color:#475569;background:#fff}
  .bio-media .bio-media-tag{
    margin-top:auto;padding:8px 10px;background:#f8fafc;border-top:1px solid var(--line);
    font-size:12px;color:#0f766e;font-weight:700;
  }
  .bio-media--full{max-width:820px;width:100%;margin:0 auto}
  .bio-media--full img{height:auto;min-height:0;object-fit:contain;cursor:zoom-in}
  .bio-row{display:grid;gap:14px}
  .bio-row + .bio-row{margin-top:2px}
  .bio-empty{
    max-width:1100px;margin:18px auto 0;background:#fff7ed;color:#9a3412;
    border:1px solid #fed7aa;border-radius:12px;padding:12px 14px;font-size:14px;
  }
  @media (max-width:760px){
    .bio-section{grid-template-columns:1fr}
  }
  /* ── Art impressionism page ──────────────────────── */
  body.art .tab.active{
    background:linear-gradient(135deg,#f59e0b,#ea580c);
    box-shadow:0 0 0 3px rgba(245,158,11,.16),var(--shadow);
  }
  .art-wrap{max-width:1100px;margin:0 auto;display:grid;gap:18px}
  .art-banner{
    background:linear-gradient(135deg,#fff7ed,#fffbeb);
    border:1px solid #fed7aa;border-radius:16px;padding:16px 18px;
  }
  .art-banner h3{margin:0 0 4px;color:#7c2d12;font-size:20px}
  .art-banner p{margin:0;color:#9a3412;font-size:14px;line-height:1.6}
  .art-compare{
    display:grid;grid-template-columns:1fr auto 1fr;gap:12px;align-items:stretch;
  }
  .art-side{
    background:#fff;border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);
    padding:16px;
  }
  .art-side h4{margin:0 0 6px;font-size:17px}
  .art-side p{margin:0 0 10px;color:#334155;line-height:1.6;font-size:14px}
  .art-side .kicker{font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.35px;margin-bottom:8px}
  .art-light .kicker{color:#0f766e}
  .art-structure .kicker{color:#7c2d12}
  .art-vs{display:grid;place-items:center;min-width:72px}
  .art-vs .vs-bubble{
    width:64px;height:64px;border-radius:999px;display:grid;place-items:center;
    background:linear-gradient(135deg,#fde68a,#fb923c);color:#7c2d12;font-weight:900;
    box-shadow:var(--shadow);border:1px solid #fdba74;
  }
  .art-bar{height:12px;border-radius:999px;background:#e2e8f0;overflow:hidden;margin:10px 0 0}
  .art-bar > span{display:block;height:100%;border-radius:999px}
  .art-bar.impressionism > span{width:78%;background:linear-gradient(90deg,#14b8a6,#38bdf8)}
  .art-bar.post > span{width:86%;background:linear-gradient(90deg,#f97316,#ef4444)}
  .art-chip-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
  .art-chip{padding:5px 10px;border-radius:999px;font-size:12px;font-weight:700;background:#f8fafc;color:#334155;border:1px solid #e2e8f0}
  .art-panel{background:#fff;border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);padding:16px}
  .art-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(210px,1fr))}
  .art-card{background:linear-gradient(180deg,#fff,#fffaf2);border:1px solid #fee2b3;border-radius:14px;padding:14px}
  .art-card h4{margin:0 0 8px;font-size:16px;color:#7c2d12}
  .art-card p{margin:0;color:#334155;font-size:14px;line-height:1.6}
  .art-artist{display:flex;align-items:center;gap:10px;margin-bottom:8px}
  .art-artist .badge{
    width:38px;height:38px;border-radius:12px;display:grid;place-items:center;
    background:#ffedd5;color:#c2410c;font-size:18px;flex-shrink:0;
  }
  .art-quote{
    background:linear-gradient(135deg,#fff7ed,#fffbeb);border-left:3px solid #f59e0b;
    padding:10px 12px;border-radius:0 10px 10px 0;font-size:13px;font-weight:700;color:#9a3412;
  }
  .art-comparison{display:grid;gap:10px;grid-template-columns:1fr auto 1fr auto 1fr;align-items:center}
  .art-step{
    background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:10px 8px;text-align:center;
    font-size:12px;color:#334155;font-weight:700;min-height:72px;display:grid;place-items:center;
  }
  .art-step em{display:block;font-style:normal;color:#7c2d12;font-weight:800;margin-top:4px}
  .art-mini-arrow{color:#fb923c;font-weight:900;font-size:22px;text-align:center}
  .art-small-title{font-size:19px;font-weight:800;color:#7c2d12;margin:0 0 4px}
  .art-small-sub{margin:0 0 12px;color:var(--muted);font-size:14px}
  @media (max-width:760px){
    .art-compare,.art-comparison{grid-template-columns:1fr}
    .art-vs{min-width:0}
    .art-mini-arrow{transform:rotate(90deg)}
  }
  /* ── DCG dynamic mechanisms page ─────────────────── */
  body.dcg .tab.active{
    background:linear-gradient(135deg,#2563eb,#0f766e);
    box-shadow:0 0 0 3px rgba(37,99,235,.15),var(--shadow);
  }
  .dcg-wrap{max-width:1100px;margin:0 auto;display:grid;gap:18px}
  .dcg-banner{
    background:linear-gradient(135deg,#eff6ff,#ecfeff);
    border:1px solid #bfdbfe;border-radius:16px;padding:16px 18px;
  }
  .dcg-banner h3{margin:0 0 4px;color:#0f172a;font-size:20px}
  .dcg-banner p{margin:0;color:#334155;font-size:14px;line-height:1.6}
  .dcg-flow{
    display:grid;grid-template-columns:1fr auto 1fr auto 1fr;gap:10px;align-items:center;
  }
  .dcg-node{
    background:#fff;border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);
    padding:14px 12px;text-align:center;min-height:96px;display:grid;place-items:center;gap:6px;
  }
  .dcg-node .label{font-size:12px;color:#64748b;font-weight:700;text-transform:uppercase;letter-spacing:.35px}
  .dcg-node .value{font-size:16px;font-weight:800;color:#0f172a}
  .dcg-arrow{font-size:30px;color:#0ea5e9;font-weight:800}
  .dcg-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(210px,1fr))}
  .dcg-card{
    background:#fff;border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);
    padding:14px 14px 12px;
  }
  .dcg-card h4{margin:0 0 8px;font-size:16px;color:#0f172a}
  .dcg-card p{margin:0 0 8px;color:#334155;font-size:14px;line-height:1.6}
  .dcg-chip-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
  .dcg-chip{padding:5px 10px;border-radius:999px;background:#eef2ff;color:#3730a3;font-size:12px;font-weight:700}
  .dcg-motion-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}
  .dcg-motion{
    background:linear-gradient(180deg,#ffffff,#f8fbff);
    border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);padding:14px;
  }
  .dcg-motion .motion-top{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}
  .dcg-motion .motion-top strong{font-size:15px;color:#0f172a}
  .dcg-motion .motion-badge{width:36px;height:36px;border-radius:12px;display:grid;place-items:center;background:#dbeafe;color:#1d4ed8;font-size:18px}
  .dcg-mini-arrow{display:block;text-align:center;color:#94a3b8;font-weight:800;margin:8px 0;font-size:18px}
  .dcg-example-rail{
    display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));
  }
  .dcg-example{
    background:#fff;border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);padding:14px;
  }
  .dcg-example .example-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px}
  .dcg-example .example-head strong{font-size:15px;color:#0f172a}
  .dcg-example .example-icon{font-size:22px}
  .dcg-seq{display:grid;gap:8px;grid-template-columns:1fr auto 1fr auto 1fr;align-items:center;margin-top:10px}
  .dcg-step{
    background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;padding:10px 8px;text-align:center;
    font-size:12px;color:#334155;font-weight:700;min-height:70px;display:grid;place-items:center;
  }
  .dcg-step em{display:block;font-style:normal;color:#0f172a;font-weight:800;margin-top:4px}
  .dcg-section-title{font-size:19px;font-weight:800;color:#0f172a;margin:0 0 4px}
  .dcg-section-sub{margin:0 0 12px;color:var(--muted);font-size:14px}
  @media (max-width:760px){
    .dcg-flow,.dcg-seq{grid-template-columns:1fr;}
    .dcg-arrow,.dcg-mini-arrow{transform:rotate(90deg);font-size:24px}
  }
  /* ── Back button ─────────────────────────────────── */
  .back-btn{
    display:inline-flex;align-items:center;gap:6px;
    padding:8px 16px;border-radius:999px;border:1px solid var(--line);
    background:#fff;color:var(--ink);font-weight:600;font-size:13px;
    cursor:pointer;transition:.15s ease;box-shadow:var(--shadow);
    -webkit-tap-highlight-color:transparent;
  }
  .back-btn:hover{transform:translateX(-2px)}
  /* ── Subject home pages ──────────────────────────── */
  .home-wrap{max-width:1100px;margin:0 auto}
  .home-banner{
    background:linear-gradient(135deg,var(--bg),var(--bg-2));
    border:1px solid var(--line);border-radius:18px;
    padding:24px 26px;margin-bottom:20px;
  }
  .home-banner h3{margin:0 0 4px;font-size:22px}
  .home-banner p{margin:0;color:var(--muted);font-size:14px}
  .home-grid{
    display:grid;gap:16px;
    grid-template-columns:repeat(auto-fill,minmax(280px,1fr));
  }
  .home-card{
    background:#fff;border:1px solid var(--line);border-radius:18px;
    box-shadow:var(--shadow);padding:24px;cursor:pointer;
    transition:transform .2s ease,box-shadow .2s ease;
    display:flex;flex-direction:column;gap:10px;
    -webkit-tap-highlight-color:transparent;
  }
  .home-card:hover{
    transform:translateY(-4px);
    box-shadow:0 20px 48px rgba(15,23,42,.12),0 4px 12px rgba(15,23,42,.06);
  }
  .hc-icon{font-size:40px;line-height:1}
  .hc-title{font-size:18px;font-weight:800;color:var(--ink)}
  .hc-desc{font-size:14px;color:var(--muted);line-height:1.5}
  .hc-arrow{margin-top:auto;font-size:20px;color:var(--brand);font-weight:900;align-self:flex-end}
  .home-card.pp-card{border-color:#c7d2fe;background:linear-gradient(160deg,#fff,#eef2ff)}
  .home-card.pp-card .hc-arrow{color:var(--brand-2)}
  /* ── Past papers page ────────────────────────────── */
  .pp-wrap{max-width:1100px;margin:0 auto;display:grid;gap:20px}
  .pp-year-label{font-size:16px;font-weight:800;color:var(--ink);margin:0 0 10px}
  .pp-file-list{display:flex;flex-direction:column;gap:8px}
  .pp-file-row{
    display:flex;align-items:center;gap:14px;
    background:#fff;border:1px solid var(--line);border-radius:14px;
    padding:14px 16px;cursor:pointer;box-shadow:var(--shadow);
    transition:transform .15s ease,box-shadow .15s ease;
    -webkit-tap-highlight-color:transparent;
  }
  .pp-file-row:hover{transform:translateX(4px);box-shadow:0 8px 24px rgba(15,23,42,.1)}
  .pp-file-icon{
    width:44px;height:44px;border-radius:12px;
    display:grid;place-items:center;font-size:22px;flex-shrink:0;
  }
  .pp-file-icon.pdf{background:rgba(239,68,68,.1);color:#dc2626}
  .pp-file-icon.audio{background:rgba(16,185,129,.1);color:#059669}
  .pp-file-name{font-size:15px;font-weight:600;color:var(--ink);flex:1}
  .pp-file-meta{font-size:12px;color:var(--muted);font-weight:600;background:var(--bg-2);padding:3px 8px;border-radius:999px}
  .pp-file-open{font-size:20px;color:#94a3b8;font-weight:900}
  /* ── File viewer modal ───────────────────────────── */
  .fv-bg{
    position:fixed;inset:0;z-index:200;
    background:rgba(15,23,42,.85);
    backdrop-filter:blur(8px);
    display:flex;flex-direction:column;
    opacity:0;pointer-events:none;
    transition:opacity .25s ease;
  }
  .fv-bg.open{opacity:1;pointer-events:auto}
  .fv-header{
    display:flex;align-items:center;gap:14px;
    padding:14px 20px;background:rgba(15,23,42,.95);color:#fff;flex-shrink:0;
  }
  .fv-header-title{
    flex:1;font-weight:700;font-size:15px;
    white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  }
  .fv-close{
    background:rgba(255,255,255,.15);border:none;border-radius:999px;
    color:#fff;font-size:22px;width:38px;height:38px;
    cursor:pointer;display:grid;place-items:center;flex-shrink:0;
    transition:background .2s;
  }
  .fv-close:hover{background:rgba(255,255,255,.28)}
  .fv-open-btn{
    background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.25);border-radius:999px;
    color:#fff;font-size:13px;font-weight:700;padding:6px 14px;
    cursor:pointer;white-space:nowrap;flex-shrink:0;
    transition:background .2s;text-decoration:none;display:inline-flex;align-items:center;gap:6px;
  }
  .fv-open-btn:hover{background:rgba(255,255,255,.24)}
  .fv-body{flex:1;display:flex;flex-direction:column;overflow-y:auto;overflow-x:hidden;-webkit-overflow-scrolling:touch;background:#1e293b}
  .fv-body iframe{width:100%;height:300vh;border:none;display:block}
  .fv-audio-wrap{
    display:flex;flex-direction:column;align-items:center;justify-content:center;
    gap:24px;padding:40px 24px;flex:1;
  }
  .fv-audio-icon{font-size:80px;line-height:1}
  .fv-audio-label{font-size:20px;font-weight:700;color:#e2e8f0;text-align:center;max-width:480px}
  .fv-audio-wrap audio{width:100%;max-width:480px;border-radius:12px;margin-top:8px}
  .tts-btn{background:rgba(49,46,129,.1);border:1px solid #c7d2fe;border-radius:50%;width:36px;height:36px;font-size:16px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;transition:background .2s;flex:0 0 auto}
  .tts-btn:hover,.tts-btn:active{background:rgba(255,255,255,.3)}
  .tts-btn.loading{opacity:.5;pointer-events:none}
</style>
</head>
<body>
<header>
  <div class="wrap brand">
    <div class="logo">L</div>
    <div>
      <h1>Léann · Study</h1>
      <small>A simpler way to learn.</small>
    </div>
  </div>
  <nav class="tabs" id="tabs"></nav>
</header>

<main>
  <section class="hero">
    <div>
      <h2 id="title">Gaeilge — 50 Verbs</h2>
      <p id="subtitle">Default card shows the present tense.</p>
    </div>
    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <button class="back-btn" id="heroBackBtn" style="display:none">&#8592; Back</button>
      <div class="hint" id="swipeHint">Slide <b>→ right</b> for past · Slide <i>← left</i> for future</div>
    </div>
  </section>
  <section id="content" class="grid"></section>
</main>

<!-- Modal reader (English) -->
<div class="modal-bg" id="modalBg" role="dialog" aria-modal="true">
  <div class="modal" id="modal">
    <div class="modal-hero">
      <img class="modal-cover" id="modalCover" src="" alt="" />
      <div class="modal-meta">
        <h2 id="modalTitle"></h2>
        <p id="modalAuthor"></p>
      </div>
      <button class="modal-close" id="modalClose" aria-label="Close">&times;</button>
    </div>
    <div class="modal-body" id="modalBody"></div>
  </div>
</div>

<!-- File viewer modal (PDFs + Audio) -->
<div class="fv-bg" id="fvBg" role="dialog" aria-modal="true">
  <div class="fv-header">
    <span class="fv-header-title" id="fvTitle"></span>
    <a class="fv-open-btn" id="fvOpenBtn" href="#" target="_blank" rel="noopener">&#8599; Open</a>
    <button class="fv-close" id="fvClose" aria-label="Close">&times;</button>
  </div>
  <div class="fv-body" id="fvBody"></div>
</div>

<script>
const SUBJECTS = __SUBJECTS__;
const VERBS = __VERBS__;
const SPANISH_VERBS = __SPANISH_VERBS__;
const SPANISH_PHRASES = __SPANISH_PHRASES__;
const IRISH_WOTD = __IRISH_WOTD__;
const BIOLOGY_MICRO_IMAGES = __BIOLOGY_MICRO_IMAGES__;
const PAST_PAPERS = __PAST_PAPERS__;

const tabs = document.getElementById('tabs');
const content = document.getElementById('content');
const title = document.getElementById('title');
const subtitle = document.getElementById('subtitle');

let active = 'Irish';
let activeView = 'home';
// Restore where we were if the page reloaded itself for an update.
try{
  const saved = JSON.parse(sessionStorage.getItem('lcView') || 'null');
  if(saved && SUBJECTS.includes(saved.active)){ active = saved.active; activeView = saved.view || 'home'; }
  sessionStorage.removeItem('lcView');
}catch(e){}

// ── Auto-update: reload when a newer version has been deployed ──
const BUILD_ID = '__BUILD_ID__';
let lastVersionCheck = 0;
function checkForUpdate(force){
  const now = Date.now();
  if(!force && now - lastVersionCheck < 15000) return;
  lastVersionCheck = now;
  let base = window.location.pathname;
  if(base.endsWith('/index.html')) base = base.slice(0, -'index.html'.length);
  else if(!base.endsWith('/')) base += '/';
  fetch(base + 'version?t=' + now, {cache:'no-store'})
    .then(r => r.ok ? r.json() : null)
    .then(d => {
      if(d && d.build && d.build !== BUILD_ID){
        try{ sessionStorage.setItem('lcView', JSON.stringify({active, view:activeView})); }catch(e){}
        window.location.reload();
      }
    })
    .catch(() => {});
}
document.addEventListener('visibilitychange', () => { if(document.visibilityState === 'visible') checkForUpdate(); });
window.addEventListener('focus', () => checkForUpdate());
window.addEventListener('pageshow', e => { if(e.persisted) checkForUpdate(true); });
setInterval(() => { if(document.visibilityState === 'visible') checkForUpdate(); }, 60000);

// ── File viewer modal ────────────────────────────────────────
const fvBg    = document.getElementById('fvBg');
const fvTitle = document.getElementById('fvTitle');
const fvBody  = document.getElementById('fvBody');
const fvOpenBtn = document.getElementById('fvOpenBtn');
document.getElementById('fvClose').addEventListener('click', closeFileViewer);
fvBg.addEventListener('click', e => { if(e.target === fvBg) closeFileViewer(); });

function openFileViewer(path, type){
  fvTitle.textContent = prettyFile(path);
  fvOpenBtn.href = path;
  fvBody.innerHTML = '';
  if(type === 'pdf'){
    const iframe = document.createElement('iframe');
    iframe.src = path;
    fvBody.appendChild(iframe);
  } else {
    const wrap = document.createElement('div');
    wrap.className = 'fv-audio-wrap';
    wrap.innerHTML =
      '<div class="fv-audio-icon">🔊</div>' +
      '<div class="fv-audio-label">' + escapeHtml(prettyFile(path)) + '</div>' +
      '<audio controls autoplay src="' + escapeHtml(path) + '"></audio>';
    fvBody.appendChild(wrap);
  }
  fvBg.classList.add('open');
  document.body.style.overflow = 'hidden';
}
function closeFileViewer(){
  fvBg.classList.remove('open');
  document.body.style.overflow = '';
  fvBody.innerHTML = '';
}

function prettyFile(path){
  const name = path.split('/').pop().replace(/\.[^.]+$/, '');
  const knownSubjects = ['english','irish','maths','dcg','art','spanish','biology'];
  const parts = name.split('-');
  const start = knownSubjects.includes(parts[0].toLowerCase()) ? 1 : 0;
  return parts.slice(start).map(p => p.charAt(0).toUpperCase() + p.slice(1)).join(' ');
}

// ── Subject home page configuration ─────────────────────────
const SUBJECT_HOMES = {
  'Irish': {
    banner: { title:'Gaeilge', desc:'Irish language revision — word of the day, verb flashcards and past exam papers.' },
    topics: [
      { key:'irish-wotd', icon:'☀️', title:'Focal an Lae · Word of the Day', desc:'A new Irish word unlocks every day — big visual, a sentence you would actually say, and audio. 50 to collect.' },
      { key:'irish-verbs', icon:'🃏', title:'Briathra · 50 Verbs', desc:'Swipeable flashcards covering present, past and future tenses for 50 essential verbs.' },
      { key:'pastpapers', icon:'📄', title:'Past Papers', desc:'Leaving Cert Irish papers (Paper 1 & 2) and listening audio files from recent years.', isPP:true },
    ]
  },
  'Spanish': {
    banner: { title:'Español', desc:'Spanish language revision — 100 spoken phrases, verb flashcards, reading vocabulary and past exam papers.' },
    topics: [
      { key:'spanish-phrases', icon:'🗣️', title:'Frases · 100 Phrases', desc:'Listen, read and say 100 Leaving Cert phrases in ten topics — real Spanish audio, hidden English, and a microphone check for your pronunciation.' },
      { key:'spanish-verbs', icon:'🃏', title:'Verbos · 50 Verbs', desc:'Swipeable flashcards covering present, preterite and future tenses for 50 essential verbs.' },
      { key:'spanish-vocab', icon:'📖', title:'Vocabulario de lectura', desc:'13 linking words for reading comprehension (según, aunque, sin embargo…) — flashcards, a quick quiz and fill-the-gap.' },
      { key:'pastpapers', icon:'📄', title:'Past Papers', desc:'Leaving Cert Spanish papers and aural audio files from recent years.', isPP:true },
    ]
  },
  'Maths': {
    banner: { title:'Mathematics', desc:'Maths revision for Leaving Certificate Ordinary Level.' },
    topics: [
      { key:'maths-stats', icon:'📊', title:'Statistics & Probability', desc:'Key concepts, formulas and 10 fully worked Ordinary Level practice questions with step-by-step solutions.' },
      { key:'pastpapers', icon:'📄', title:'Past Papers', desc:'Leaving Cert Maths papers (Paper 1 & Paper 2) from recent years.', isPP:true },
    ]
  },
  'DCG': {
    banner: { title:'Design & Communication Graphics', desc:'DCG revision — dynamic mechanisms and past exam papers.' },
    topics: [
      { key:'dcg-mechanisms', icon:'⚙️', title:'Dynamic Mechanisms', desc:'Motion types, mechanism examples and key exam vocabulary with visual input→mechanism→output flow diagrams.' },
      { key:'pastpapers', icon:'📄', title:'Past Papers', desc:'Leaving Cert DCG papers (Section A & B/C) from recent years.', isPP:true },
    ]
  },
  'Art': {
    banner: { title:'Art History & Appreciation', desc:'Art revision — style comparisons, key artists and past exam papers.' },
    topics: [
      { key:'art-impressionism', icon:'🎨', title:'Impressionism vs Post-Impressionism', desc:'Visual comparison of the two movements, key artists and phrases you need for exam answers.' },
      { key:'pastpapers', icon:'📄', title:'Past Papers', desc:'Leaving Cert Art papers and illustration papers from recent years.', isPP:true },
    ]
  },
  'Biology': {
    banner: { title:'Biology', desc:'Biology revision — microbiology and photosynthesis notes with diagrams, plus past exam papers.' },
    topics: [
      { key:'bio-micro', icon:'🔬', title:'Microbiology', desc:'One-page revision guide built from your micro notes with matched cell diagrams and exam tips.' },
      { key:'bio-photo', icon:'🌱', title:'Photosynthesis', desc:'From simple to exam-ready: inputs and outputs, chloroplasts, the two stages, key equations and memory tricks.' },
      { key:'pastpapers', icon:'📄', title:'Past Papers', desc:'Leaving Cert Biology papers (A and B/C sections) from recent years.', isPP:true },
    ]
  },
  'English': {
    banner: { title:'English', desc:'English revision — novel study notes and past exam papers.' },
    topics: [
      { key:'english-books', icon:'📚', title:'Books & Notes', desc:'Study notes for prescribed texts, including Purple Hibiscus by Chimamanda Ngozi Adichie.' },
      { key:'pastpapers', icon:'📄', title:'Past Papers', desc:'Leaving Cert English papers (Paper 1 & Paper 2) from recent years.', isPP:true },
    ]
  },
};

function renderHome(subject){
  const config = SUBJECT_HOMES[subject];
  if(!config) return;
  title.textContent = config.banner.title;
  subtitle.textContent = config.banner.desc;
  content.className = '';
  let h = '<div class="home-wrap"><div class="home-grid">';
  config.topics.forEach(t => {
    h += '<div class="home-card' + (t.isPP ? ' pp-card' : '') + '" data-topic="' + t.key + '">';
    h += '<div class="hc-icon">' + t.icon + '</div>';
    h += '<div class="hc-title">' + t.title + '</div>';
    h += '<div class="hc-desc">' + t.desc + '</div>';
    h += '<div class="hc-arrow">→</div>';
    h += '</div>';
  });
  h += '</div></div>';
  content.innerHTML = h;
  content.querySelectorAll('.home-card').forEach(card => {
    card.addEventListener('click', () => { activeView = card.dataset.topic; renderTabs(); renderContent(); });
  });
}

function renderPastPapers(subject){
  const files = PAST_PAPERS[subject] || [];
  title.textContent = subject + ' — Past Papers';
  subtitle.textContent = 'Click a file to open it. PDFs open inline; audio plays in the browser.';
  content.className = '';
  if(!files.length){
    content.innerHTML = '<div class="bio-empty">No past papers found for ' + subject + '.</div>';
    return;
  }
  const groups = {};
  files.forEach(path => {
    const m = path.match(/(\d{4})\./);
    const year = m ? m[1] : 'Other';
    if(!groups[year]) groups[year] = [];
    groups[year].push(path);
  });
  let h = '<div class="pp-wrap">';
  Object.keys(groups).sort().reverse().forEach(year => {
    h += '<div><div class="pp-year-label">' + year + '</div><div class="pp-file-list">';
    groups[year].forEach(path => {
      const ext = path.split('.').pop().toLowerCase();
      const isPdf = ext === 'pdf';
      const iconClass = isPdf ? 'pdf' : 'audio';
      const icon = isPdf ? '📄' : '🔊';
      h += '<div class="pp-file-row" data-path="' + escapeHtml(path) + '" data-type="' + (isPdf ? 'pdf' : 'audio') + '">';
      h += '<div class="pp-file-icon ' + iconClass + '">' + icon + '</div>';
      h += '<div class="pp-file-name">' + escapeHtml(prettyFile(path)) + '</div>';
      h += '<div class="pp-file-meta">' + ext.toUpperCase() + '</div>';
      h += '<div class="pp-file-open">›</div>';
      h += '</div>';
    });
    h += '</div></div>';
  });
  h += '</div>';
  content.innerHTML = h;
  content.querySelectorAll('.pp-file-row').forEach(row => {
    row.addEventListener('click', () => openFileViewer(row.dataset.path, row.dataset.type));
  });
}

const ENGLISH_BOOKS = [
  {
    title: 'Purple Hibiscus',
    author: 'Chimamanda Ngozi Adichie',
    cover: 'english/purple_hibiscus/cover.jpg',
    notes: 'english/purple_hibiscus/notes.txt',
  },
];

// Modal logic
const modalBg   = document.getElementById('modalBg');
const modalClose = document.getElementById('modalClose');
const modalCover = document.getElementById('modalCover');
const modalTitle = document.getElementById('modalTitle');
const modalAuthor = document.getElementById('modalAuthor');
const modalBody  = document.getElementById('modalBody');

function openBook(book){
  modalCover.src = book.cover;
  modalCover.alt = book.title + ' cover';
  modalTitle.textContent = book.title;
  modalAuthor.textContent = book.author;
  modalBody.innerHTML = '<p style="color:#a78bfa">Loading notes…</p>';
  modalBg.classList.add('open');
  document.body.style.overflow = 'hidden';
  fetch(book.notes)
    .then(r => r.text())
    .then(txt => { modalBody.innerHTML = parseNotes(txt); })
    .catch(() => { modalBody.innerHTML = '<p>Could not load notes.</p>'; });
}
function closeBook(){
  modalBg.classList.remove('open');
  document.body.style.overflow = '';
}
modalClose.addEventListener('click', closeBook);
modalBg.addEventListener('click', e => { if(e.target === modalBg) closeBook(); });
document.addEventListener('keydown', e => { if(e.key === 'Escape'){ closeBook(); closeFileViewer(); } });

function parseNotes(txt){
  const lines = txt.split('\n');
  let html = '';
  let inUl = false;
  const closeUl = () => { if(inUl){ html += '</ul>'; inUl = false; } };

  const isHeading = l => {
    // All-caps words, or short lines with no trailing punctuation that look like titles
    if(!l.trim()) return false;
    if(/^(Key Themes|Important Characters|Symbols|Style and Techniques|Quotes to Learn|Sample Exam Points|Overview|Plot Summary)/.test(l)) return 'h1';
    if(/^\d+\.\s/.test(l) || /^(Why|How|Discuss|For the Leaving)/.test(l)) return 'h2';
    if(/^(Exam Point:|Exam phrase:|Exam Point$)/.test(l.trim())) return 'exam';
    return false;
  };

  for(let i=0; i<lines.length; i++){
    const raw = lines[i];
    const l = raw.trim();
    if(!l){ closeUl(); html += ''; continue; }
    const h = isHeading(l);
    if(h === 'h1'){ closeUl(); html += `<div class="notes-h1">${l}</div>`; continue; }
    if(h === 'h2'){ closeUl(); html += `<div class="notes-h2">${l}</div>`; continue; }
    if(h === 'exam'){
      closeUl();
      // peek ahead for the exam text
      const next = lines[i+1] ? lines[i+1].trim() : '';
      const body = next && !isHeading(next) ? next : '';
      if(body){ i++; }
      html += `<div class="exam-tip">${body}</div>`;
      continue;
    }
    // quoted lines
    if(l.startsWith('"') && l.endsWith('"')){
      closeUl();
      html += `<div class="quote-block">${l}</div>`;
      continue;
    }
    // short lines (likely bullet items when under a heading)
    if(l.length < 80 && !l.endsWith('.') && !l.endsWith(':') && i > 0 && !isHeading(lines[i-1] ? lines[i-1].trim() : '')){
      if(!inUl){ html += '<ul class="notes-ul">'; inUl = true; }
      html += `<li>${l}</li>`;
    } else {
      closeUl();
      html += `<p class="notes-p">${l}</p>`;
    }
  }
  closeUl();
  return html;
}

function escapeHtml(s){
  return s
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function titleFromFilename(name){
  return name
    .replace(/\.[^.]+$/, '')
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, c => c.toUpperCase());
}

function bioImageForTitle(title){
  const t = title.toLowerCase();
  if(t.includes('bacterial cell structure')) return 'bacterial_cell.jpeg';
  if(t.includes('virus structure')) return 'virus.jpeg';
  if(t.includes('yeast cell')) return 'yeast_cell.jpeg';
  if(t.includes('microscopic plant vs animal cell')) return 'animal_plant_cell.jpeg';
  if(t.includes('bacterial reproduction')) return 'bacterial_cell.jpeg';
  return null;
}

function buildMicroPage(txt){
  const blocks = txt.split(/\n\s*\n/).map(b => b.trim()).filter(Boolean);
  let html = '<div class="bio-wrap">';
  html += '<section class="bio-banner"><h3>Mircobiology — One Pager</h3>';
  html += '<p>Built from your micro notes and diagram set.</p></section>';

  blocks.forEach(block => {
    const lines = block.split('\n').map(l => l.trim()).filter(Boolean);
    if(!lines.length) return;
    const first = lines[0];
    const imageName = bioImageForTitle(first);
    html += '<section class="bio-row">';
    html += '<div class="bio-section' + (imageName ? '' : ' bio-section--textonly') + '">';
    html += '<section class="bio-note-card">';
    html += '<h4>' + escapeHtml(first) + '</h4>';
    lines.slice(1).forEach(line => {
      if(/^\d+$/.test(line)) return;
      if(line.startsWith('👉')){
        html += '<div class="bio-tip">' + escapeHtml(line) + '</div>';
      } else {
        html += '<p class="bio-note-line">' + escapeHtml(line) + '</p>';
      }
    });
    html += '</section>';

    if(imageName){
      const safeName = encodeURIComponent(imageName);
      const caption = titleFromFilename(imageName);
      html += '<figure class="bio-media">';
      html += '<img loading="lazy" src="biology/micro/' + safeName + '" alt="' + escapeHtml(caption) + '" />';
      html += '<figcaption>' + escapeHtml(caption) + '</figcaption>';
      html += '<div class="bio-media-tag">Matched visual for this cell type</div>';
      html += '</figure>';
    }

    html += '</div></section>';
  });

  html += '</div>';
  return html;
}

function renderBiology(){
  title.textContent = 'Biology — Mircobiology';
  subtitle.textContent = 'One-page revision from micro.txt and your microbiology images.';
  content.className = '';
  content.innerHTML = '<div class="bio-empty">Loading microbiology notes…</div>';
  fetch('biology/micro/micro.txt')
    .then(r => {
      if(!r.ok) throw new Error('missing notes');
      return r.text();
    })
    .then(txt => { content.innerHTML = buildMicroPage(txt); })
    .catch(() => {
      content.innerHTML = '<div class="bio-empty">Could not load biology/micro.txt.</div>';
    });
}

function renderPhotosynthesis(){
  title.textContent = 'Biology — Photosynthesis';
  subtitle.textContent = 'How plants make food, from simple to exam-ready. Tap the diagram to open it full size.';
  content.className = '';
  const src = 'biology/photosynthesis/photosynthesis.webp';
  let html = '<div class="bio-wrap">';
  html += '<section class="bio-banner"><h3>Photosynthesis — One Pager</h3>';
  html += '<p>Light energy + carbon dioxide + water → glucose + oxygen (6CO₂ + 6H₂O → C₆H₁₂O₆ + 6O₂).</p></section>';
  html += '<figure class="bio-media bio-media--full">';
  html += '<a href="' + src + '" target="_blank" rel="noopener">';
  html += '<img src="' + src + '" alt="Photosynthesis infographic: inputs and outputs, where it happens in the chloroplast, the light-dependent and light-independent stages, and the word and balanced chemical equations" />';
  html += '</a>';
  html += '<div class="bio-media-tag">Exam tip: mention chlorophyll, light, CO₂, water, glucose and O₂</div>';
  html += '</figure>';
  html += '</div>';
  content.innerHTML = html;
}

function buildArtPage(txt){
  let html = '<div class="art-wrap">';
  html += '<section class="art-banner">';
  html += '<h3>Impressionism vs Post-Impressionism</h3>';
  html += '<p>This one-pager turns the notes into a quick visual comparison: light vs structure, observation vs interpretation, and the artists most likely to appear in exams.</p>';
  html += '</section>';

  html += '<section class="art-compare">';
  html += '<article class="art-side art-light">';
  html += '<div class="kicker">Impressionism</div>';
  html += '<h4>Capture a moment in time</h4>';
  html += '<p>Think <strong>light</strong>, <strong>colour</strong> and <strong>atmosphere</strong>. Artists painted outdoors and used loose, visible brushstrokes.</p>';
  html += '<div class="art-bar impressionism"><span></span></div>';
  html += '<div class="art-chip-row">';
  ['Plein air', 'Loose brushwork', 'Natural light', 'Everyday scenes'].forEach(chip => html += '<span class="art-chip">' + chip + '</span>');
  html += '</div></article>';
  html += '<div class="art-vs"><div class="vs-bubble">VS</div></div>';
  html += '<article class="art-side art-structure">';
  html += '<div class="kicker">Post-Impressionism</div>';
  html += '<h4>More emotion, structure and meaning</h4>';
  html += '<p>Think <strong>bold shapes</strong>, <strong>expressive colour</strong> and more personal interpretation. It reacts against pure observation.</p>';
  html += '<div class="art-bar post"><span></span></div>';
  html += '<div class="art-chip-row">';
  ['Structure', 'Emotion', 'Symbolic meaning', 'Personal interpretation'].forEach(chip => html += '<span class="art-chip">' + chip + '</span>');
  html += '</div></article>';
  html += '</section>';

  html += '<section class="art-panel">';
  html += '<div class="art-small-title">Quick visual comparison</div>';
  html += '<p class="art-small-sub">Use this sequence in answers to show how the two styles differ.</p>';
  html += '<div class="art-comparison">';
  html += '<div class="art-step">Light, air, moment<em>Impressionism</em></div>';
  html += '<div class="art-mini-arrow">→</div>';
  html += '<div class="art-step">Brushstroke, shape, colour<em>How it is painted</em></div>';
  html += '<div class="art-mini-arrow">→</div>';
  html += '<div class="art-step">Emotion, symbol, meaning<em>Post-Impressionism</em></div>';
  html += '</div>';
  html += '</section>';

  html += '<section class="art-panel">';
  html += '<div class="art-small-title">Key artists</div>';
  html += '<div class="art-grid">';
  [
    {icon:'🌤️', name:'Claude Monet', text:'Painted the same scene at different times to show changing light and atmosphere.'},
    {icon:'💃', name:'Edgar Degas', text:'Focused on dancers, movement and unusual viewpoints.'},
    {icon:'🌾', name:'Pierre-Auguste Renoir', text:'Used soft, warm colours for social scenes and people enjoying life.'},
    {icon:'🌋', name:'Vincent van Gogh', text:'Used swirling brushwork and intense colour to express emotion.'},
    {icon:'🧱', name:'Paul Cézanne', text:'Built forms with geometric shapes and influenced Cubism.'},
    {icon:'🌺', name:'Paul Gauguin', text:'Used symbolic colour and simplified scenes with stronger meaning.'},
  ].forEach(item => {
    html += '<article class="art-card">';
    html += '<div class="art-artist"><div class="badge">' + item.icon + '</div><h4>' + item.name + '</h4></div>';
    html += '<p>' + item.text + '</p>';
    html += '</article>';
  });
  html += '</div></section>';

  html += '<section class="art-panel">';
  html += '<div class="art-small-title">Exam phrases and memory trick</div>';
  html += '<div class="art-quote">“capture the impression of light” · “momentary effects of atmosphere” · “art based on emotion rather than observation”</div>';
  html += '<div class="art-chip-row">';
  ['Impressionism = I see light', 'Post-Impressionism = I feel it', 'Mention an artist', 'Mention a subject'].forEach(chip => html += '<span class="art-chip">' + chip + '</span>');
  html += '</div>';
  html += '</section>';

  html += '</div>';
  return html;
}

function renderArt(){
  title.textContent = 'Art — Impressionism vs Post-Impressionism';
  subtitle.textContent = 'Simple comparison visuals built from the impressionism notes.';
  content.className = '';
  content.innerHTML = '<div class="bio-empty">Loading art notes…</div>';
  fetch('art/impressionism/impressionism_vs_post_impressionism.txt')
    .then(r => {
      if(!r.ok) throw new Error('missing notes');
      return r.text();
    })
    .then(txt => { content.innerHTML = buildArtPage(txt); })
    .catch(() => {
      content.innerHTML = '<div class="bio-empty">Could not load art/impressionism/impressionism_vs_post_impressionism.txt.</div>';
    });
}

function parseDcgSections(txt){
  return txt.split(/\n\s*\n/).map(block => block.trim()).filter(Boolean).map(block => {
    const lines = block.split('\n').map(l => l.trim()).filter(Boolean);
    return {
      title: lines[0] || '',
      body: lines.slice(1),
    };
  });
}

function renderDCGSection(section){
  const title = section.title.toLowerCase();
  if(title.startsWith('in simple terms')) return '';
  if(title.startsWith('what “dynamic” means')) return '';
  if(title.startsWith('the main idea')) return '';
  return '';
}

function buildDCGPage(txt){
  const sections = parseDcgSections(txt);
  let html = '<div class="dcg-wrap">';
  html += '<section class="dcg-banner">';
  html += '<h3>Dynamic Mechanisms</h3>';
  html += '<p>A dynamic mechanism is a moving system that changes one type of motion into another. The visuals below show input motion, the mechanism, and the output motion in one glance.</p>';
  html += '</section>';

  html += '<section class="dcg-card">';
  html += '<div class="dcg-section-title">Motion flow</div>';
  html += '<p class="dcg-section-sub">Think: input motion → mechanism → output motion.</p>';
  html += '<div class="dcg-flow">';
  html += '<div class="dcg-node"><span class="label">Input</span><span class="value">What you do</span><span>Pedals, motor, push</span></div>';
  html += '<div class="dcg-arrow">→</div>';
  html += '<div class="dcg-node"><span class="label">Mechanism</span><span class="value">Moving parts</span><span>Gears, cams, linkages</span></div>';
  html += '<div class="dcg-arrow">→</div>';
  html += '<div class="dcg-node"><span class="label">Output</span><span class="value">What it makes happen</span><span>Spin, lift, sweep, slide</span></div>';
  html += '</div></section>';

  html += '<section><div class="dcg-section-title">Motion types</div>';
  html += '<p class="dcg-section-sub">The exam usually wants you to name the motion before and after the mechanism acts on it.</p>';
  html += '<div class="dcg-motion-grid">';
  [
    {icon:'🌀', title:'Rotary motion', text:'Spinning motion like a wheel, gear, or motor shaft.', tag:'Spin'},
    {icon:'➡️', title:'Linear motion', text:'Straight-line motion like a drawer sliding or a push.', tag:'Straight line'},
    {icon:'↔️', title:'Reciprocating motion', text:'Back-and-forth in a straight line, like a piston.', tag:'Back and forth'},
    {icon:'〰️', title:'Oscillating motion', text:'Back-and-forth in an arc, like a pendulum or wiper.', tag:'Swing'},
  ].forEach(item => {
    html += '<article class="dcg-motion">';
    html += '<div class="motion-top"><strong>' + item.title + '</strong><span class="motion-badge">' + item.icon + '</span></div>';
    html += '<p>' + item.text + '</p>';
    html += '<div class="dcg-chip-row"><span class="dcg-chip">' + item.tag + '</span></div>';
    html += '</article>';
  });
  html += '</div></section>';

  html += '<section><div class="dcg-section-title">Common examples</div>';
  html += '<p class="dcg-section-sub">Each example shows the motion change as a simple three-step visual.</p>';
  html += '<div class="dcg-example-rail">';
  [
    {icon:'🚲', title:'Bicycle gears', a:'Legs turn pedals', b:'Gears transfer motion', c:'Wheel turns faster or slower', hint:'Changes speed and force'},
    {icon:'🪟', title:'Windscreen wipers', a:'Motor spins', b:'Linkage changes the motion', c:'Wipers sweep across the screen', hint:'Circular → oscillating'},
    {icon:'🚪', title:'Door hinge', a:'Push the door', b:'Hinge controls rotation', c:'Door rotates open', hint:'Linear → rotary'},
  ].forEach(item => {
    html += '<article class="dcg-example">';
    html += '<div class="example-head"><strong>' + item.title + '</strong><span class="example-icon">' + item.icon + '</span></div>';
    html += '<div class="dcg-seq">';
    html += '<div class="dcg-step">Input<em>' + item.a + '</em></div>';
    html += '<div class="dcg-mini-arrow">→</div>';
    html += '<div class="dcg-step">Mechanism<em>' + item.b + '</em></div>';
    html += '<div class="dcg-mini-arrow">→</div>';
    html += '<div class="dcg-step">Output<em>' + item.c + '</em></div>';
    html += '</div>';
    html += '<div class="bio-tip" style="margin-top:12px">' + item.hint + '</div>';
    html += '</article>';
  });
  html += '</div></section>';

  html += '<section><div class="dcg-section-title">Key mechanism cards</div>';
  html += '<div class="dcg-grid">';
  [
    {title:'Crank and slider', body:'Used in engines. Rotary motion is changed into reciprocating motion.', chips:['Engine pistons', 'Rotary → reciprocating']},
    {title:'Cam and follower', body:'A cam is a shaped rotating piece. As it turns, the follower moves up and down.', chips:['Very important', 'Rotary → up/down']},
    {title:'Gear system', body:'Gears transfer motion and change speed, force, or direction.', chips:['Speed change', 'Direction change']},
    {title:'Linkages', body:'Connected bars can change the direction of motion or make movement smoother.', chips:['Change direction', 'Controlled movement']},
  ].forEach(item => {
    html += '<article class="dcg-card">';
    html += '<h4>' + item.title + '</h4>';
    html += '<p>' + item.body + '</p>';
    html += '<div class="dcg-chip-row">' + item.chips.map(chip => '<span class="dcg-chip">' + chip + '</span>').join('') + '</div>';
    html += '</article>';
  });
  html += '</div></section>';

  html += '<section class="dcg-card">';
  html += '<h4>Exam sentence</h4>';
  html += '<p>“A dynamic mechanism is a system of moving parts that transmits and transforms motion from an input motion to an output motion.”</p>';
  html += '<div class="bio-tip">Move in → mechanism → different move out</div>';
  html += '</section>';

  html += '</div>';
  return html;
}

function renderDCG(){
  title.textContent = 'DCG — Dynamic Mechanisms';
  subtitle.textContent = 'Simple motion visuals built from dynamic_mechanisms.txt.';
  content.className = '';
  content.innerHTML = '<div class="bio-empty">Loading dynamic mechanisms…</div>';
  fetch('dcg/dynamic_mechanisms.txt')
    .then(r => {
      if(!r.ok) throw new Error('missing notes');
      return r.text();
    })
    .then(txt => { content.innerHTML = buildDCGPage(txt); })
    .catch(() => {
      content.innerHTML = '<div class="bio-empty">Could not load dcg/dynamic_mechanisms.txt.</div>';
    });
}

function renderMaths(){
  title.textContent = 'Maths — Statistics & Probability';
  subtitle.textContent = 'Interactive guide · Leaving Certificate Ordinary Level';
  content.className = '';

  const CONCEPTS = [
    {icon:'📊', name:'Mean (Average)',
     formula:'Mean = Σx ÷ n',
     body:'Add all values together, then divide by the number of values. The mean is the most common average but can be affected by very large or small numbers (outliers).',
     tips:['Add all values first to find Σx','Then divide by n (the count of values)','The mean is sensitive to outliers — the median may be more appropriate']},
    {icon:'📏', name:'Median',
     formula:'Middle value when data is arranged in order',
     body:'Sort all values from smallest to largest. The median is the middle value. If there is an even number of values, find the mean of the two middle values.',
     tips:['Always sort the data first','For n values: median position = ½(n + 1)','The median is NOT affected by outliers']},
    {icon:'🎯', name:'Mode',
     formula:'The value that appears most often in the data set',
     body:'The mode is the most frequently occurring value. A data set can have no mode, one mode, or multiple modes.',
     tips:['Easiest to spot from a frequency table — look for the highest frequency','A data set can have more than one mode','Useful for categorical or discrete data']},
    {icon:'📐', name:'Range & Interquartile Range (IQR)',
     formula:'Range = Max − Min      IQR = Q₃ − Q₁',
     body:'The range measures overall spread. The IQR measures the spread of the middle 50% of the data, making it resistant to outliers.',
     tips:['Range = largest value minus smallest value','Q₁ = lower quartile (25th %), Q₃ = upper quartile (75th %)','A smaller IQR means the data is more consistent']},
    {icon:'📋', name:'Frequency Tables',
     formula:'Mean = Σ(f × x) ÷ Σf',
     body:'A frequency table records how often each value occurs. To find the mean, multiply each value (x) by its frequency (f), sum those products, then divide by the total frequency.',
     tips:['Σf = total number of data items — always verify this matches the given total','The mode is the value with the highest frequency','Use columns: x | f | f×x — then sum each column']},
    {icon:'🎲', name:'Basic Probability',
     formula:'P(A) = Number of favourable outcomes ÷ Total number of outcomes',
     body:'Probability is always between 0 (impossible) and 1 (certain). The sample space S is the list of all possible outcomes. Always count carefully before calculating.',
     tips:['List the full sample space before calculating','0 ≤ P(A) ≤ 1 always','P(A) = n(A) ÷ n(S)']},
    {icon:'🔄', name:'Complementary Events',
     formula:"P(A') = 1 − P(A)",
     body:"The complement of A is everything that is NOT A. Their probabilities always add to 1. Especially useful for 'at least one' questions.",
     tips:['"At least one" → use 1 − P(none at all)','P(A) + P(not A) = 1 always','Use this when the complement is simpler to calculate']},
    {icon:'⛔', name:'Mutually Exclusive Events',
     formula:'P(A or B) = P(A) + P(B)',
     body:'Events A and B are mutually exclusive if they cannot both happen at the same time. For example, a single card cannot be both a heart and a club.',
     tips:['Cannot happen simultaneously — P(A and B) = 0','Simply add their individual probabilities','Example: rolling a 3 or a 5 on one die']},
    {icon:'⚙️', name:'Independent Events',
     formula:'P(A and B) = P(A) × P(B)',
     body:'Events are independent if the outcome of one has no effect on the other. Draw a tree diagram to organise outcomes and multiply along the branches.',
     tips:['Outcomes do not affect each other','Multiply the individual probabilities','Tree diagrams: multiply along branches, add between branches']},
    {icon:'🪙', name:'Bernoulli Trials',
     formula:'P(X = r) = C(n,r) × pʳ × qⁿ⁻ʳ     where q = 1 − p',
     body:'A Bernoulli trial has exactly two outcomes: success (probability p) or failure (q = 1 − p). When the trial is repeated n times, use the binomial formula. C(n,r) = n! ÷ (r! × (n−r)!)',
     tips:['Identify n (trials), r (successes needed), p (probability of success)','q = 1 − p (probability of failure)','C(n,r) = n! ÷ (r!(n−r)!) — Pascals Triangle is a useful shortcut']},
    {icon:'💡', name:'Expected Value',
     formula:'E(X) = Σ [ x × P(x) ]',
     body:'The expected value is the long-run average outcome. Multiply each possible outcome by its probability, then sum all results. A game is fair if E(X) equals the cost to play.',
     tips:['List all outcomes and their probabilities first','Multiply each outcome by its probability then add all results','If E(X) > cost to play, the game favours the player']},
  ];

  const QS = [
    {num:1, topic:'Measures of Central Tendency',
     q:'The marks of 9 students in a test are: 45, 67, 52, 78, 67, 89, 45, 67, 90.<br>Find: (a) the mode &nbsp; (b) the median &nbsp; (c) the mean &nbsp; (d) the range.',
     ans:'<p><strong>First, sort the data:</strong> 45, 45, 52, 67, 67, 67, 78, 89, 90</p>'+
         '<div class="step"><strong>(a) Mode</strong> — most frequent value: <strong>67</strong> (appears 3 times)</div>'+
         '<div class="step"><strong>(b) Median</strong> — 9 values so median = 5th value: <strong>67</strong></div>'+
         '<div class="step"><strong>(c) Mean</strong> — Σx = 45+45+52+67+67+67+78+89+90 = 600<br>Mean = 600 ÷ 9 ≈ <strong>66.7</strong></div>'+
         '<div class="step"><strong>(d) Range</strong> = 90 − 45 = <strong>45</strong></div>'+
         '<div class="answer">Mode = 67 &nbsp;·&nbsp; Median = 67 &nbsp;·&nbsp; Mean ≈ 66.7 &nbsp;·&nbsp; Range = 45</div>'},
    {num:2, topic:'Frequency Tables',
     q:'Goals scored by a football team in 20 matches:<br><br>'+
       '<table style="border-collapse:collapse;font-size:13px;margin:4px 0">'+
       '<tr><td style="padding:4px 14px;background:#f0fdfa;font-weight:700">Goals</td>'+
       '<td style="padding:4px 12px;background:#f0fdfa">0</td><td style="padding:4px 12px;background:#f0fdfa">1</td>'+
       '<td style="padding:4px 12px;background:#f0fdfa">2</td><td style="padding:4px 12px;background:#f0fdfa">3</td>'+
       '<td style="padding:4px 12px;background:#f0fdfa">4</td></tr>'+
       '<tr><td style="padding:4px 14px;font-weight:700">Frequency</td>'+
       '<td style="padding:4px 12px">2</td><td style="padding:4px 12px">5</td>'+
       '<td style="padding:4px 12px">8</td><td style="padding:4px 12px">3</td>'+
       '<td style="padding:4px 12px">2</td></tr></table><br>'+
       'Find: (a) the modal number of goals &nbsp; (b) the mean number of goals per match.',
     ans:'<div class="step"><strong>(a) Mode</strong> — highest frequency is 8, which corresponds to <strong>2 goals</strong></div>'+
         '<div class="step"><strong>(b) Mean</strong> — calculate Σ(f×x):<br>'+
         '(0×2)+(1×5)+(2×8)+(3×3)+(4×2) = 0+5+16+9+8 = 38<br>'+
         'Σf = 2+5+8+3+2 = 20<br>Mean = 38 ÷ 20 = <strong>1.9 goals per match</strong></div>'+
         '<div class="answer">Mode = 2 goals &nbsp;·&nbsp; Mean = 1.9 goals per match</div>'},
    {num:3, topic:'Basic Probability',
     q:'A bag contains 4 red, 3 blue and 5 green balls. One ball is picked at random.<br>Find: (a) P(red) &nbsp; (b) P(blue) &nbsp; (c) P(not green) &nbsp; (d) P(red or blue)',
     ans:'<div class="step"><strong>Total balls</strong> = 4 + 3 + 5 = <strong>12</strong></div>'+
         '<div class="step"><strong>(a) P(red)</strong> = 4/12 = <strong>1/3</strong></div>'+
         '<div class="step"><strong>(b) P(blue)</strong> = 3/12 = <strong>1/4</strong></div>'+
         '<div class="step"><strong>(c) P(not green)</strong> = 1 − 5/12 = <strong>7/12</strong></div>'+
         '<div class="step"><strong>(d) P(red or blue)</strong> — mutually exclusive, so add:<br>4/12 + 3/12 = <strong>7/12</strong></div>'+
         '<div class="answer">P(red)=1/3 &nbsp;·&nbsp; P(blue)=1/4 &nbsp;·&nbsp; P(not green)=7/12 &nbsp;·&nbsp; P(red or blue)=7/12</div>'},
    {num:4, topic:'Two Dice — Sample Space',
     q:'Two fair dice are thrown. Find the probability that:<br>(a) the sum equals 8 &nbsp; (b) both dice show the same number &nbsp; (c) the sum is greater than 9',
     ans:'<div class="step"><strong>Total outcomes</strong> = 6 × 6 = <strong>36</strong></div>'+
         '<div class="step"><strong>(a) Sum = 8:</strong> (2,6),(3,5),(4,4),(5,3),(6,2) → 5 outcomes<br>P = <strong>5/36</strong></div>'+
         '<div class="step"><strong>(b) Doubles:</strong> (1,1),(2,2),(3,3),(4,4),(5,5),(6,6) → 6 outcomes<br>P = 6/36 = <strong>1/6</strong></div>'+
         '<div class="step"><strong>(c) Sum &gt; 9:</strong> Sum=10: (4,6),(5,5),(6,4) · Sum=11: (5,6),(6,5) · Sum=12: (6,6) → 6 outcomes<br>P = 6/36 = <strong>1/6</strong></div>'+
         '<div class="answer">P(sum=8)=5/36 &nbsp;·&nbsp; P(doubles)=1/6 &nbsp;·&nbsp; P(sum&gt;9)=1/6</div>'},
    {num:5, topic:'Complementary Events',
     q:'The probability of rain on any day in June is 0.35. Two days are chosen at random.<br>(a) Find P(no rain on a given day).<br>(b) Find P(rain on at least one of the two days).',
     ans:'<div class="step"><strong>(a) P(no rain)</strong> = 1 − 0.35 = <strong>0.65</strong></div>'+
         '<div class="step"><strong>(b) “At least one”</strong> → use complement:<br>P(no rain on either day) = 0.65 × 0.65 = 0.4225<br>P(rain on at least one day) = 1 − 0.4225 = <strong>0.5775</strong></div>'+
         '<div class="answer">P(no rain) = 0.65 &nbsp;·&nbsp; P(rain on at least one day) = 0.5775</div>'},
    {num:6, topic:'Playing Cards',
     q:'A card is drawn at random from a standard deck of 52 cards. Find:<br>(a) P(heart) &nbsp; (b) P(king) &nbsp; (c) P(heart or king) &nbsp; (d) P(red card)',
     ans:'<div class="step"><strong>(a) P(heart)</strong> = 13/52 = <strong>1/4</strong> &nbsp;(13 hearts in the deck)</div>'+
         '<div class="step"><strong>(b) P(king)</strong> = 4/52 = <strong>1/13</strong> &nbsp;(4 kings in the deck)</div>'+
         '<div class="step"><strong>(c) P(heart or king)</strong> — NOT mutually exclusive (king of hearts is both):<br>P = 13/52 + 4/52 − 1/52 = <strong>16/52 = 4/13</strong></div>'+
         '<div class="step"><strong>(d) P(red card)</strong> = 26/52 = <strong>1/2</strong> &nbsp;(hearts + diamonds = 26 red cards)</div>'+
         '<div class="answer">P(heart)=1/4 &nbsp;·&nbsp; P(king)=1/13 &nbsp;·&nbsp; P(heart or king)=4/13 &nbsp;·&nbsp; P(red)=1/2</div>'},
    {num:7, topic:'Independent Events',
     q:'P(Aoife passes maths) = 0.7. P(Ciarán passes maths) = 0.6. The tests are independent.<br>Find the probability that: (a) both pass &nbsp; (b) both fail &nbsp; (c) at least one passes',
     ans:'<div class="step"><strong>Failures:</strong> P(Aoife fails) = 0.3 &nbsp;·&nbsp; P(Ciarán fails) = 0.4</div>'+
         '<div class="step"><strong>(a) Both pass</strong> = 0.7 × 0.6 = <strong>0.42</strong></div>'+
         '<div class="step"><strong>(b) Both fail</strong> = 0.3 × 0.4 = <strong>0.12</strong></div>'+
         '<div class="step"><strong>(c) At least one passes</strong> = 1 − P(both fail) = 1 − 0.12 = <strong>0.88</strong></div>'+
         '<div class="answer">P(both pass)=0.42 &nbsp;·&nbsp; P(both fail)=0.12 &nbsp;·&nbsp; P(at least one)=0.88</div>'},
    {num:8, topic:'Bernoulli Trials',
     q:'A biased coin has P(heads) = 0.6. The coin is tossed 5 times.<br>Find the probability of: (a) exactly 3 heads &nbsp; (b) at least 4 heads',
     ans:'<div class="step"><strong>Setup:</strong> n = 5, p = 0.6, q = 0.4 &nbsp;·&nbsp; Formula: P(X=r) = C(n,r) × p<sup>r</sup> × q<sup>n−r</sup></div>'+
         '<div class="step"><strong>(a) P(X = 3):</strong><br>C(5,3) = 10<br>P = 10 × 0.6<sup>3</sup> × 0.4<sup>2</sup> = 10 × 0.216 × 0.16 = <strong>0.3456</strong></div>'+
         '<div class="step"><strong>(b) P(X ≥ 4) = P(X=4) + P(X=5):</strong><br>P(X=4) = C(5,4) × 0.6<sup>4</sup> × 0.4 = 5 × 0.1296 × 0.4 = 0.2592<br>P(X=5) = 1 × 0.6<sup>5</sup> = 0.07776<br>P(X≥4) = 0.2592 + 0.07776 = <strong>0.3370</strong></div>'+
         '<div class="answer">P(exactly 3 heads) = 0.3456 &nbsp;·&nbsp; P(at least 4 heads) ≈ 0.337</div>'},
    {num:9, topic:'Expected Value',
     q:'A game costs €3 to play. You roll a fair die and win:<br>• €10 if you roll a 6 &nbsp;• €4 if you roll a 5 &nbsp;• €0 otherwise<br><br>(a) Find the expected winnings per game. &nbsp; (b) Is the game fair?',
     ans:'<div class="step"><strong>Outcomes:</strong> Win €10 (P=1/6) &nbsp;·&nbsp; Win €4 (P=1/6) &nbsp;·&nbsp; Win €0 (P=4/6)</div>'+
         '<div class="step"><strong>(a) E(winnings)</strong> = (10×1/6) + (4×1/6) + (0×4/6) = 10/6 + 4/6 = 14/6 ≈ <strong>€2.33</strong></div>'+
         '<div class="step"><strong>Net</strong> = €2.33 − €3.00 (cost) = <strong>−€0.67</strong></div>'+
         '<div class="step"><strong>(b)</strong> A game is fair when E(winnings) = cost to play.<br>Here €2.33 &lt; €3.00 so the game is <strong>NOT fair</strong> — you expect to lose €0.67 per game on average.</div>'+
         '<div class="answer">E(winnings) ≈ €2.33 &nbsp;·&nbsp; Net per game = −€0.67 &nbsp;·&nbsp; NOT a fair game</div>'},
    {num:10, topic:'Venn Diagrams & Conditional Probability',
     q:'In a class of 30 students, 18 study French and 14 study German. 6 study both languages.<br>(a) How many study French only? &nbsp;(b) How many study neither language?<br>(c) Find P(a randomly chosen student studies French).<br>(d) Given a student studies German, find P(they also study French).',
     ans:'<div class="step"><strong>Venn diagram:</strong> French only = 18−6 = 12 &nbsp;·&nbsp; Both = 6 &nbsp;·&nbsp; German only = 14−6 = 8<br>Total in at least one language = 12+6+8 = 26</div>'+
         '<div class="step"><strong>(a) French only</strong> = 18 − 6 = <strong>12</strong></div>'+
         '<div class="step"><strong>(b) Neither</strong> = 30 − 26 = <strong>4</strong></div>'+
         '<div class="step"><strong>(c) P(French)</strong> = 18/30 = <strong>3/5</strong></div>'+
         '<div class="step"><strong>(d) Conditional probability</strong> — restricted to German students (14):<br>P(French | German) = 6/14 = <strong>3/7</strong></div>'+
         '<div class="answer">French only=12 &nbsp;·&nbsp; Neither=4 &nbsp;·&nbsp; P(French)=3/5 &nbsp;·&nbsp; P(French|German)=3/7</div>'},
  ];

  let h = '<div class="maths-wrap">';
  h += '<div style="display:flex;gap:12px;justify-content:center;flex-wrap:wrap;padding:16px 0 8px">' +
    '<img src="maths/statistics_probability/statistics.png" alt="Statistics" style="max-width:100%;width:auto;max-height:320px;border-radius:10px;box-shadow:0 4px 16px rgba(0,0,0,.35);object-fit:contain">' +
    '<img src="maths/statistics_probability/probability.png" alt="Probability" style="max-width:100%;width:auto;max-height:320px;border-radius:10px;box-shadow:0 4px 16px rgba(0,0,0,.35);object-fit:contain">' +
    '</div>';
  h += '<div><div class="maths-section-title">📖 Key Concepts</div>';
  h += '<p class="maths-section-sub">Click any concept to expand the explanation and formula.</p>';
  h += '<div class="concept-list">';
  CONCEPTS.forEach(c => {
    h += '<details class="concept-item"><summary class="concept-hdr">';
    h += '<span class="c-icon">' + c.icon + '</span><span>' + c.name + '</span>';
    h += '<span class="c-chevron">›</span></summary>';
    h += '<div class="concept-body"><p>' + c.body + '</p>';
    h += '<div class="formula">' + c.formula + '</div>';
    h += '<ul>' + c.tips.map(t => '<li>' + t + '</li>').join('') + '</ul>';
    h += '</div></details>';
  });
  h += '</div></div>';
  h += '<div><div class="maths-section-title">✏️ Practice Questions</div>';
  h += '<p class="maths-section-sub">LC Ordinary Level style — tap a question to reveal the full worked solution.</p>';
  h += '<div class="qa-list">';
  QS.forEach(q => {
    h += '<div class="qa-card"><div class="qa-q">';
    h += '<span class="qa-num">' + q.num + '</span>';
    h += '<div class="qa-qtext">' + q.q + '<div class="qa-subtext">Topic: ' + q.topic + '</div></div>';
    h += '<button class="qa-toggle" aria-label="Show answer">+</button></div>';
    h += '<div class="qa-ans">' + q.ans + '</div></div>';
  });
  h += '</div></div></div>';
  content.innerHTML = h;

  content.querySelectorAll('.qa-q').forEach(row => {
    row.addEventListener('click', () => {
      const ans = row.nextElementSibling;
      const btn = row.querySelector('.qa-toggle');
      const isOpen = ans.classList.toggle('open');
      btn.classList.toggle('open', isOpen);
    });
  });
}

function renderTabs(){
  if(active === 'Spanish') document.body.className = 'spanish';
  else if(active === 'English') document.body.className = 'english';
  else if(active === 'Art') document.body.className = 'art';
  else if(active === 'DCG') document.body.className = 'dcg';
  else if(active === 'Maths') document.body.className = 'maths';
  else document.body.className = '';
  // Swipe hint only when on verb card views
  const hint = document.getElementById('swipeHint');
  if(hint) hint.classList.toggle('visible',
    (active==='Irish' && activeView==='irish-verbs') ||
    (active==='Spanish' && activeView==='spanish-verbs'));
  // Back button
  const backBtn = document.getElementById('heroBackBtn');
  if(backBtn){
    backBtn.style.display = activeView !== 'home' ? 'inline-flex' : 'none';
    backBtn.textContent = '\u2190 ' + active;
    backBtn.onclick = () => { activeView = 'home'; renderTabs(); renderContent(); };
  }
  tabs.innerHTML = '';
  SUBJECTS.forEach(s => {
    const b = document.createElement('button');
    b.className = 'tab' + (s===active ? ' active' : '');
    b.textContent = s;
    b.onclick = () => { active = s; activeView = 'home'; renderTabs(); renderContent(); };
    tabs.appendChild(b);
  });
}

function renderContent(){
  spStop();  // leaving or re-entering any page silences the phrase audio
  if(activeView === 'home'){ renderHome(active); return; }
  if(activeView === 'pastpapers'){ renderPastPapers(active); return; }
  if(activeView === 'maths-stats'){ renderMaths(); return; }
  if(activeView === 'english-books'){ renderEnglishBooks(); return; }
  if(activeView === 'irish-wotd'){ renderIrishWotd(); return; }
  if(activeView === 'irish-verbs'){ renderIrishVerbs(); return; }
  if(activeView === 'spanish-verbs'){ renderSpanishVerbs(); return; }
  if(activeView === 'spanish-vocab'){ renderSpanishVocab(); return; }
  if(activeView === 'spanish-phrases'){ renderSpanishPhrases(); return; }
  if(activeView === 'bio-micro'){ renderBiology(); return; }
  if(activeView === 'bio-photo'){ renderPhotosynthesis(); return; }
  if(activeView === 'art-impressionism'){ renderArt(); return; }
  if(activeView === 'dcg-mechanisms'){ renderDCG(); return; }
  renderHome(active);
}

function renderEnglishBooks(){
  title.textContent = 'English — Books & Notes';
  subtitle.textContent = 'Tap a book to open your study notes.';
  content.className = '';
  content.innerHTML = '';
  const shelf = document.createElement('div');
  shelf.className = 'shelf';
  ENGLISH_BOOKS.forEach(book => {
    const wrap = document.createElement('div');
    wrap.className = 'book-wrap';
    wrap.setAttribute('role','button');
    wrap.setAttribute('tabindex','0');
    wrap.innerHTML = `
        <img class="book-cover" src="${book.cover}" alt="${book.title} cover" />
        <div class="book-label">${book.title}<small>${book.author}</small></div>`;
    wrap.addEventListener('click', () => openBook(book));
    wrap.addEventListener('keydown', e => { if(e.key==='Enter'||e.key===' ') openBook(book); });
    shelf.appendChild(wrap);
  });
  content.appendChild(shelf);
}

// ── Irish word of the day (Focal an Lae) ─────────────────────
const WD_THEMES = {
  tech:['#6366f1','#06b6d4'], music:['#ec4899','#8b5cf6'], film:['#f43f5e','#f59e0b'],
  feel:['#f97316','#facc15'], social:['#eab308','#f472b6'], food:['#ef4444','#f97316'],
  sport:['#10b981','#0ea5e9'], life:['#14b8a6','#22c55e'],
};
const GA_DAYS = ['Dé Domhnaigh','Dé Luain','Dé Máirt','Dé Céadaoin','Déardaoin','Dé hAoine','Dé Sathairn'];
const GA_MONTHS = ['Eanáir','Feabhra','Márta','Aibreán','Bealtaine','Meitheamh','Iúil','Lúnasa','Meán Fómhair','Deireadh Fómhair','Samhain','Nollaig'];
const WD_LOADED_AT = Date.now();
let wotdSel = IRISH_WOTD.today;
let wotdTimer = null;

function wdGrad(theme){ const g = WD_THEMES[theme] || WD_THEMES.life; return '--g1:' + g[0] + ';--g2:' + g[1]; }
function wdCountdown(){
  const left = Math.max(0, IRISH_WOTD.secondsToNext - Math.floor((Date.now() - WD_LOADED_AT) / 1000));
  if(left === 0) return 'Focal nua anois!';
  const h = Math.floor(left / 3600), m = Math.floor(left % 3600 / 60);
  return '⏳ Focal nua i ' + (h ? h + 'u ' : '') + m + 'n';
}
function wdStreak(){
  // Days in a row this device has opened Focal an Lae (just for fun; stored on the phone only).
  try{
    const today = new Date().toDateString();
    const d = JSON.parse(localStorage.getItem('wdStreak') || '{}');
    if(d.last !== today){
      const y = new Date(Date.now() - 86400000).toDateString();
      d.count = (d.last === y) ? (d.count || 0) + 1 : 1;
      d.last = today;
      localStorage.setItem('wdStreak', JSON.stringify(d));
    }
    return d.count || 1;
  }catch(e){ return 0; }
}
function speakGa(text, btn){
  let base = window.location.pathname;
  if(base.endsWith('/index.html')) base = base.slice(0, -'index.html'.length);
  else if(!base.endsWith('/')) base += '/';
  const url = new URL(base + 'tts', window.location.origin);
  url.searchParams.set('lang', 'ga');
  url.searchParams.set('text', text);
  if(btn) btn.classList.add('loading');
  const done = () => btn && btn.classList.remove('loading');
  const audio = new Audio(url.toString());
  audio.addEventListener('playing', done, {once:true});
  audio.addEventListener('ended', done, {once:true});
  audio.addEventListener('error', () => { done(); alert('Irish speech is unavailable right now.'); }, {once:true});
  const p = audio.play();
  if(p) p.catch(done);
}

function renderIrishWotd(){
  title.textContent = 'Gaeilge — Focal an Lae';
  subtitle.textContent = 'One new word every day. Come back tomorrow to unlock the next one!';
  content.className = '';
  const W = IRISH_WOTD;
  if(!W.words.length){
    content.innerHTML = '<div class="bio-empty">Tosóidh Focal an Lae go luath — the first word unlocks soon!</div>';
    return;
  }
  if(wotdSel < 0 || wotdSel >= W.words.length) wotdSel = W.words.length - 1;
  const w = W.words[wotdSel];
  const isToday = wotdSel === W.today;
  const now = new Date();
  const streak = wdStreak();
  let h = '<div class="wd-wrap">';
  h += '<div class="wd-top"><div class="wd-date">📅 ' + GA_DAYS[now.getDay()] + ' ' + now.getDate() + ' ' + GA_MONTHS[now.getMonth()] + '</div>';
  h += '<div class="wd-pills">' + (streak ? '<span class="wd-pill">🔥 ' + streak + ' lá as a chéile</span>' : '');
  h += '<span class="wd-pill" id="wdCount">' + wdCountdown() + '</span></div></div>';

  h += '<article class="wd-hero">';
  h += '<div class="wd-visual" style="' + wdGrad(w.theme) + '">';
  h += '<span class="wd-badge">' + (isToday ? '☀️ FOCAL AN LAE' : 'FOCAL #' + w.n) + '</span>';
  h += '<div class="wd-emoji">' + w.scene + '</div></div>';
  h += '<div class="wd-body">';
  h += '<div class="wd-label">' + (isToday ? 'Inniu · Today' : 'Focal ' + w.n + ' de ' + W.total) + '</div>';
  h += '<div class="wd-wordrow"><h2 class="wd-word">' + escapeHtml(w.ga) + '</h2>';
  h += '<button class="wd-say" id="wdSayWord" title="Hear the word">🔊</button></div>';
  h += '<div class="wd-en">' + escapeHtml(w.en) + '</div>';
  h += '<div class="wd-pos">' + escapeHtml(w.pos) + '</div>';
  h += '<div class="wd-sentence"><div class="wd-ga">' + svBold(w.ex) + '</div>';
  h += '<button class="wd-say" id="wdSaySentence" title="Hear the sentence">🔊</button></div>';
  h += '<button class="wd-reveal" id="wdReveal">👀 Cad a chiallaíonn sé? · Show English</button>';
  h += '<div class="wd-trans" id="wdTrans">“' + escapeHtml(w.exEn) + '”</div>';
  if(w.tip) h += '<div class="wd-tip">💡 ' + escapeHtml(w.tip) + '</div>';
  h += '<div class="wd-nav"><button id="wdPrev"' + (wotdSel <= 0 ? ' disabled' : '') + '>← Roimhe</button>';
  h += isToday ? '' : '<button id="wdToday">☀️ Inniu</button>';
  h += '<button id="wdNext"' + (wotdSel >= W.words.length - 1 ? ' disabled' : '') + '>Ar aghaidh →</button></div>';
  h += '</div></article>';

  h += '<section><div class="wd-col-head"><h4>🏅 Do bhailiúchán · Your collection</h4>';
  h += '<span>' + W.unlocked + ' / ' + W.total + ' focal</span></div>';
  h += '<div class="wd-bar"><div style="width:' + Math.round(W.unlocked / W.total * 100) + '%"></div></div>';
  h += '<div class="wd-grid">';
  for(let i = 0; i < W.total; i++){
    const u = W.words[i];
    if(u){
      h += '<button class="wd-tile' + (i === wotdSel ? ' sel' : '') + '" data-i="' + i + '" style="' + wdGrad(u.theme) + '">';
      h += '<span class="t-emoji">' + u.scene.split(/(?=\p{Extended_Pictographic})/u)[0] + '</span>' + escapeHtml(u.ga) + '</button>';
    } else {
      const wait = i - (W.unlocked - 1);
      h += '<div class="wd-tile locked"><span class="t-emoji">🔒</span>' + (wait === 1 ? 'Amárach' : 'i gceann ' + wait + ' lá') + '</div>';
    }
  }
  h += '</div></section></div>';
  content.innerHTML = h;

  document.getElementById('wdSayWord').onclick = e => speakGa(w.ga, e.currentTarget);
  document.getElementById('wdSaySentence').onclick = e => speakGa(svPlain(w.ex), e.currentTarget);
  document.getElementById('wdReveal').onclick = e => {
    document.getElementById('wdTrans').classList.add('show');
    e.currentTarget.style.display = 'none';
  };
  const go = i => { wotdSel = i; renderIrishWotd(); window.scrollTo({top:0, behavior:'smooth'}); };
  const prev = document.getElementById('wdPrev'); if(prev) prev.onclick = () => go(wotdSel - 1);
  const next = document.getElementById('wdNext'); if(next) next.onclick = () => go(wotdSel + 1);
  const tod = document.getElementById('wdToday'); if(tod) tod.onclick = () => go(W.today);
  content.querySelectorAll('.wd-tile[data-i]').forEach(t => t.onclick = () => go(+t.dataset.i));

  clearInterval(wotdTimer);
  wotdTimer = setInterval(() => {
    const el = document.getElementById('wdCount');
    if(!el){ clearInterval(wotdTimer); return; }
    el.textContent = wdCountdown();
    if(el.textContent === 'Focal nua anois!') checkForUpdate(true);
  }, 30000);
}

function renderIrishVerbs(){
  title.textContent = 'Gaeilge — 50 Verbs';
  subtitle.textContent = 'Default card shows the present tense.';
  content.className = 'grid';
  content.innerHTML = '';
  VERBS.forEach((v, i) => content.appendChild(buildCard(v, i+1)));
}

// ── Spanish reading vocabulary (Vocabulario de lectura) ─────
const SV_TYPES = {
  source:   { label:'Who says?',  sym:'🗣️', color:'#0891b2', bg:'#ecfeff', hint:'Tells you the source of the information.' },
  contrast: { label:'Contrast',   sym:'⚖️', color:'#e11d48', bg:'#fff1f2', hint:'Something unexpected or opposite comes next.' },
  addition: { label:'Adding',     sym:'➕', color:'#059669', bg:'#ecfdf5', hint:'Adds more to what was said.' },
  cause:    { label:'Cause · why', sym:'💡', color:'#2563eb', bg:'#eff6ff', hint:'Gives the reason.' },
  result:   { label:'Result · so', sym:'➡️', color:'#7c3aed', bg:'#f5f3ff', hint:'Gives the consequence.' },
  time:     { label:'Time',       sym:'⏳', color:'#d97706', bg:'#fffbeb', hint:'Two things at once, or something continuing.' },
  amount:   { label:'Amount',     sym:'📊', color:'#475569', bg:'#f1f5f9', hint:'How much or how many.' },
};
const SPANISH_VOCAB = [
  { es:'según', en:'according to', type:'source', scene:'📰 🗣️', ex:'**Según** el periódico, mañana va a llover.', exEn:'According to the newspaper, it is going to rain tomorrow.', gap:'___ el periódico, mañana va a llover.', fill:'según', tip:'Look for it at the start of reading texts: según los expertos… = according to the experts…' },
  { es:'aunque', en:'although / even though', type:'contrast', scene:'🌧️ 🏖️', ex:'**Aunque** llueve, vamos a la playa.', exEn:'Although it is raining, we are going to the beach.', gap:'___ llueve, vamos a la playa.', fill:'aunque', tip:'Followed by a verb: aunque llueve.' },
  { es:'además', en:'besides / in addition / also', type:'addition', scene:'💶 ➕ 🛋️', ex:'El piso es barato; **además**, es muy cómodo.', exEn:'The flat is cheap; besides, it is very comfortable.', gap:'El piso es barato; ___, es muy cómodo.', fill:'además', tip:'más = more → además = and more on top.' },
  { es:'sin embargo', en:'however', type:'contrast', scene:'📚 👉 ❌', ex:'Estudié mucho; **sin embargo**, suspendí el examen.', exEn:'I studied a lot; however, I failed the exam.', gap:'Estudié mucho; ___, suspendí el examen.', fill:'sin embargo', tip:'Usually between commas, like "however" in English.' },
  { es:'a pesar de', en:'despite / in spite of', type:'contrast', scene:'⛈️ ⚽', ex:'Jugamos al fútbol **a pesar de** la lluvia.', exEn:'We played football despite the rain.', gap:'Jugamos al fútbol ___ la lluvia.', fill:'a pesar de', tip:'Followed by a noun: a pesar de la lluvia (aunque needs a verb).' },
  { es:'no… sino…', en:'not… but (rather)…', type:'contrast', scene:'🩺 ❌ → 👩‍🏫 ✅', ex:'Mi madre **no** es médica **sino** profesora.', exEn:'My mother is not a doctor but a teacher.', gap:'Mi madre no es médica ___ profesora.', fill:'sino', tip:'Corrects the first idea: not X, but Y instead.' },
  { es:'ya que', en:'since / because / as', type:'cause', scene:'📝 → 🏠', ex:'No salgo esta noche **ya que** tengo deberes.', exEn:'I am not going out tonight since I have homework.', gap:'No salgo esta noche ___ tengo deberes.', fill:'ya que', avoid:['por eso'], tip:'Same job as porque — it introduces the reason.' },
  { es:'por eso', en:"that's why / for that reason", type:'result', scene:'😩🍽️ → 🍔', ex:'Tengo hambre; **por eso** voy a comer.', exEn:'I am hungry; that is why I am going to eat.', gap:'Tengo hambre; ___ voy a comer.', fill:'por eso', avoid:['ya que'], tip:'eso = that → "for that (reason)".' },
  { es:'mientras', en:'while / whereas', type:'time', scene:'🎧 + 📖', ex:'Escucho música **mientras** estudio.', exEn:'I listen to music while I study.', gap:'Escucho música ___ estudio.', fill:'mientras', tip:'Two things happening at the same time.' },
  { es:'todavía', en:'still / yet', type:'time', scene:'🎂20 🏠 ⏳', ex:'Tengo veinte años y **todavía** vivo con mis padres.', exEn:'I am twenty and I still live with my parents.', gap:'Tengo veinte años y ___ vivo con mis padres.', fill:'todavía', tip:'todavía no = not yet.' },
  { es:'incluso', en:'even / including', type:'addition', scene:'🎉 👨‍👩‍👧 ➕ 👵', ex:'Todos vinieron a la fiesta, **incluso** mi abuela.', exEn:'Everyone came to the party, even my grandmother.', gap:'Todos vinieron a la fiesta, ___ mi abuela.', fill:'incluso', tip:'Adds something surprising: even…' },
  { es:'la mayoría (de)', en:'most / the majority (of)', type:'amount', scene:'🧑🧑🧑🧑📱 · 🧑', ex:'**La mayoría** de los jóvenes tiene móvil.', exEn:'Most young people have a mobile phone.', gap:'___ de los jóvenes tiene móvil.', fill:'la mayoría', tip:'mayor = bigger → the bigger part.' },
  { es:'la falta de', en:'the lack of', type:'amount', scene:'🛏️ ❌ 😴', ex:'**La falta de** sueño afecta a muchos estudiantes.', exEn:'The lack of sleep affects many students.', gap:'___ sueño afecta a muchos estudiantes.', fill:'la falta de', tip:'faltar = to be missing → what is missing.' },
];
let svMode = 'cards';
let svFilter = null;

function svShuffle(a){
  a = a.slice();
  for(let i=a.length-1;i>0;i--){ const j=Math.floor(Math.random()*(i+1)); [a[i],a[j]]=[a[j],a[i]]; }
  return a;
}
function svBold(s){ return escapeHtml(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>'); }
function svPlain(s){ return s.replace(/\*\*/g, ''); }
function svChip(type){
  const t = SV_TYPES[type];
  return '<span class="sv-chip" style="color:' + t.color + ';background:' + t.bg + '">' + t.sym + ' ' + t.label + '</span>';
}
function speakEs(text){
  if(!window.speechSynthesis) return;
  speechSynthesis.cancel();
  const utt = new SpeechSynthesisUtterance(text);
  utt.lang = 'es-ES';
  const v = speechSynthesis.getVoices().find(v => v.lang.toLowerCase().startsWith('es'));
  if(v) utt.voice = v;
  speechSynthesis.speak(utt);
}

function renderSpanishVocab(){
  title.textContent = 'Español — Vocabulario de lectura';
  subtitle.textContent = 'Linking words that unlock reading comprehension. Each colour shows what the word does in a sentence.';
  content.className = '';
  let h = '<div class="sv-wrap">';
  h += '<div class="sv-modes">';
  [['cards','🃏 Tarjetas'],['quiz','❓ Quiz'],['gap','✏️ Fill the gap']].forEach(([k,l]) => {
    h += '<button class="sv-mode' + (svMode===k?' active':'') + '" data-mode="' + k + '">' + l + '</button>';
  });
  h += '</div><div id="svBody"></div></div>';
  content.innerHTML = h;
  content.querySelectorAll('.sv-mode').forEach(b => b.addEventListener('click', () => {
    svMode = b.dataset.mode; renderSpanishVocab();
  }));
  if(svMode === 'cards') svRenderCards();
  else svStartQuiz(svMode, SPANISH_VOCAB);
}

function svRenderCards(){
  const body = document.getElementById('svBody');
  let h = '<div class="sv-legend">';
  h += '<button class="sv-chip sv-chip-btn' + (svFilter===null?' on':'') + '" data-type="">All 13</button>';
  Object.keys(SV_TYPES).forEach(k => {
    const t = SV_TYPES[k];
    h += '<button class="sv-chip sv-chip-btn' + (svFilter===k?' on':'') + '" data-type="' + k + '" style="color:' + t.color + ';background:' + t.bg + ';--c:' + t.color + '" title="' + escapeHtml(t.hint) + '">' + t.sym + ' ' + t.label + '</button>';
  });
  h += '</div>';
  if(svFilter) h += '<div class="sv-hintline" style="border-color:' + SV_TYPES[svFilter].color + '">' + SV_TYPES[svFilter].sym + ' ' + escapeHtml(SV_TYPES[svFilter].hint) + '</div>';
  h += '<p class="sv-howto">Tap a card to flip it · 🔊 to hear it</p><div class="sv-grid">';
  SPANISH_VOCAB.forEach((w, i) => {
    if(svFilter && w.type !== svFilter) return;
    const t = SV_TYPES[w.type];
    h += '<div class="sv-card" data-i="' + i + '" style="--c:' + t.color + ';--cbg:' + t.bg + '">';
    h += '<button class="sv-say" data-say="' + i + '" title="Listen">🔊</button>';
    h += '<div class="sv-front"><div class="sv-scene">' + w.scene + '</div>';
    h += '<div class="sv-es">' + escapeHtml(w.es) + '</div>' + svChip(w.type) + '</div>';
    h += '<div class="sv-back"><div class="sv-scene sm">' + w.scene + '</div>';
    h += '<div class="sv-en">' + escapeHtml(w.en) + '</div>';
    h += '<div class="sv-ex">' + svBold(w.ex) + '<br><i>' + escapeHtml(w.exEn) + '</i></div>';
    h += '<div class="sv-tip">💡 ' + escapeHtml(w.tip) + '</div></div>';
    h += '</div>';
  });
  h += '</div>';
  body.innerHTML = h;
  body.querySelectorAll('.sv-chip-btn').forEach(b => b.addEventListener('click', () => {
    svFilter = b.dataset.type || null; svRenderCards();
  }));
  body.querySelectorAll('.sv-card').forEach(c => c.addEventListener('click', () => c.classList.toggle('flipped')));
  body.querySelectorAll('.sv-say').forEach(b => b.addEventListener('click', e => {
    e.stopPropagation();
    const w = SPANISH_VOCAB[+b.dataset.say];
    const card = b.closest('.sv-card');
    speakEs(card.classList.contains('flipped') ? svPlain(w.ex) : w.es.replace('…', '').replace(' (de)', ''));
  }));
}

function svBuildQuestion(w, kind){
  let pool = SPANISH_VOCAB.filter(o => o !== w);
  if(kind === 'gap' && w.avoid) pool = pool.filter(o => !w.avoid.includes(o.fill));
  const distract = svShuffle(pool).slice(0, 3);
  if(kind === 'gap'){
    return { w, kind, label:'Fill the gap', prompt:escapeHtml(w.gap).replace('___', '<span class="gap">?</span>'),
      answer:w.fill, options:svShuffle([w.fill].concat(distract.map(o => o.fill))) };
  }
  if(kind === 'en-es'){
    return { w, kind, label:'Which Spanish word means…', prompt:escapeHtml(w.en),
      answer:w.es, options:svShuffle([w.es].concat(distract.map(o => o.es))) };
  }
  return { w, kind, label:'What does this mean?', prompt:escapeHtml(w.es),
    answer:w.en, options:svShuffle([w.en].concat(distract.map(o => o.en))) };
}

function svStartQuiz(mode, words){
  const qs = svShuffle(words).map((w, i) =>
    svBuildQuestion(w, mode === 'gap' ? 'gap' : (i % 2 ? 'en-es' : 'es-en')));
  const state = { mode, qs, i:0, score:0, missed:[] };
  svRenderQuestion(state);
}

function svRenderQuestion(state){
  const body = document.getElementById('svBody');
  const q = state.qs[state.i];
  const t = SV_TYPES[q.w.type];
  const pct = Math.round(state.i / state.qs.length * 100);
  let h = '<div class="sv-quiz">';
  h += '<div class="sv-meta"><span>Question ' + (state.i+1) + ' of ' + state.qs.length + '</span><span>✅ ' + state.score + '</span></div>';
  h += '<div class="sv-progress"><div style="width:' + pct + '%"></div></div>';
  h += '<div class="sv-qhead"><div class="sv-scene">' + q.w.scene + '</div>';
  h += '<div><div class="sv-prompt-label">' + q.label + '</div>';
  h += '<div class="sv-prompt">' + q.prompt + '</div></div></div>';
  h += '<div class="sv-opts">';
  q.options.forEach((o, k) => {
    h += '<button class="sv-opt" data-k="' + k + '"><span class="sv-key">' + 'ABCD'[k] + '</span>' + escapeHtml(o) + '</button>';
  });
  h += '</div><div id="svFeedback"></div></div>';
  body.innerHTML = h;
  body.querySelectorAll('.sv-opt').forEach(btn => btn.addEventListener('click', () => {
    const chosen = q.options[+btn.dataset.k];
    const ok = chosen === q.answer;
    if(ok) state.score++; else state.missed.push(q.w);
    body.querySelectorAll('.sv-opt').forEach(b => {
      b.disabled = true;
      if(q.options[+b.dataset.k] === q.answer) b.classList.add('right');
    });
    if(!ok) btn.classList.add('wrong');
    let f = '<div class="sv-feedback ' + (ok ? 'ok' : 'bad') + '" style="border-left-color:' + t.color + '">';
    f += (ok ? '✅ <b>¡Correcto!</b> ' : '❌ <b>' + escapeHtml(q.w.es) + '</b> = <b>' + escapeHtml(q.w.en) + '</b> ');
    f += svChip(q.w.type) + '<br>' + svBold(q.w.ex) + '<br><i>' + escapeHtml(q.w.exEn) + '</i>';
    f += '<div class="sv-tip">💡 ' + escapeHtml(q.w.tip) + '</div></div>';
    f += '<div class="sv-actions" style="margin-top:12px"><button class="sv-btn" id="svNext">' +
      (state.i + 1 < state.qs.length ? 'Next →' : 'See results') + '</button>' +
      '<button class="sv-btn ghost" id="svSay">🔊 Listen</button></div>';
    document.getElementById('svFeedback').innerHTML = f;
    document.getElementById('svSay').onclick = () => speakEs(svPlain(q.w.ex));
    const next = document.getElementById('svNext');
    next.focus();
    next.onclick = () => {
      state.i++;
      if(state.i < state.qs.length) svRenderQuestion(state); else svRenderResults(state);
    };
  }));
}

function svRenderResults(state){
  const body = document.getElementById('svBody');
  const total = state.qs.length;
  const msg = state.score === total ? '¡Perfecto! 🎉' : state.score >= total * 0.7 ? '¡Muy bien! 👏' : '¡Sigue practicando! 💪';
  let h = '<div class="sv-quiz"><div class="sv-score">' + state.score + ' / ' + total + '</div>';
  h += '<div style="font-size:18px;font-weight:800">' + msg + '</div>';
  if(state.missed.length){
    h += '<div><b>Words to review:</b><div class="sv-missed">';
    state.missed.forEach(w => {
      h += '<div class="sv-missed-row" style="border-left-color:' + SV_TYPES[w.type].color + '"><span class="sv-scene sm">' + w.scene + '</span><span><b>' + escapeHtml(w.es) + '</b> = ' + escapeHtml(w.en) + '</span></div>';
    });
    h += '</div></div>';
  }
  h += '<div class="sv-actions">';
  if(state.missed.length) h += '<button class="sv-btn" id="svRetryMissed">Practise missed words</button>';
  h += '<button class="sv-btn' + (state.missed.length ? ' ghost' : '') + '" id="svRetry">Start again</button></div></div>';
  body.innerHTML = h;
  document.getElementById('svRetry').onclick = () => svStartQuiz(state.mode, SPANISH_VOCAB);
  const rm = document.getElementById('svRetryMissed');
  if(rm) rm.onclick = () => svStartQuiz(state.mode, state.missed);
}

// ── Spanish phrases (Frases): listen, read, say ──────────────
// 100 phrases in ten topics. One card at a time: Spanish text, real audio (MP3 when
// recorded, server/browser speech otherwise), English hidden until asked for, and a
// microphone check that compares what the learner said with the phrase.
let spTopic = null;      // topic key, or null for the topic list
let spIndex = 0;         // phrase position inside the topic
let spDone = false;      // end-of-set screen
let spListenFirst = false;
const spAudio = { el:null, token:0 };
let spRec = null;

function spTopics(){ return SPANISH_PHRASES.topics; }
function spTopicPhrases(key){
  return SPANISH_PHRASES.phrases.filter(p => p.topic === key).sort((a, b) => a.order - b.order);
}
function spState(){
  try{ return JSON.parse(localStorage.getItem('esPhrases') || '{}') || {}; }catch(e){ return {}; }
}
function spSave(fn){
  const s = spState();
  s.heard = s.heard || {}; s.said = s.said || {}; s.pos = s.pos || {};
  fn(s);
  try{ localStorage.setItem('esPhrases', JSON.stringify(s)); }catch(e){}
}
function spBase(){
  let b = window.location.pathname;
  if(b.endsWith('/index.html')) b = b.slice(0, -'index.html'.length);
  else if(!b.endsWith('/')) b += '/';
  return b;
}
function spNarration(p){ return (p.narration || p.spanish).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim(); }

function spStop(){
  spAudio.token++;
  if(spAudio.el){
    try{ spAudio.el.pause(); spAudio.el.removeAttribute('src'); spAudio.el.load(); }catch(e){}
  }
  if(window.speechSynthesis) speechSynthesis.cancel();
  if(spRec){ try{ spRec.abort(); }catch(e){} spRec = null; }
}

// Plays one phrase. Order of sources: the recorded MP3, the server's Spanish speech, the browser's own voice.
// setState(kind) updates the button: loading | playing | replay | failed.
function spPlay(p, setState){
  spStop();
  const token = spAudio.token;
  const el = spAudio.el || (spAudio.el = new Audio());
  el.preload = 'auto';
  const sources = [];
  if(p.audioUrl) sources.push(p.audioUrl);
  sources.push(spBase() + 'tts?lang=es&text=' + encodeURIComponent(spNarration(p)));
  let i = 0;
  setState('loading');
  const live = () => token === spAudio.token;
  const speakFallback = () => {
    if(!live()) return;
    if(!window.speechSynthesis){ setState('failed'); return; }
    const utt = new SpeechSynthesisUtterance(spNarration(p).replace('...', ''));
    utt.lang = 'es-ES';
    const v = speechSynthesis.getVoices().find(v => v.lang.toLowerCase().startsWith('es'));
    if(v) utt.voice = v;
    utt.onstart = () => { if(live()) setState('playing'); };
    utt.onend = () => { if(live()) setState('replay'); };
    utt.onerror = () => { if(live()) setState('failed'); };
    speechSynthesis.cancel();
    speechSynthesis.speak(utt);
    // Some browsers never fire onstart: give up on the spinner after a moment.
    setTimeout(() => { if(live() && !speechSynthesis.speaking) setState(speechSynthesis.pending ? 'loading' : 'failed'); }, 2500);
  };
  const tryNext = () => {
    if(!live()) return;
    if(i >= sources.length){ speakFallback(); return; }
    const src = sources[i++];
    el.onplaying = () => { if(live()) setState('playing'); };
    el.onended = () => { if(live()) setState('replay'); };
    el.onerror = () => tryNext();
    el.onstalled = null;
    el.src = src;
    const pr = el.play();
    if(pr && pr.catch) pr.catch(err => {
      if(!live()) return;
      // NotAllowedError = autoplay policy: no point trying another source without a tap.
      if(err && err.name === 'NotAllowedError') setState('failed'); else tryNext();
    });
  };
  tryNext();
}

// Very forgiving word match for the microphone check: accents and punctuation ignored.
const SP_NUMBERS = { cero:0, uno:1, una:1, dos:2, tres:3, cuatro:4, cinco:5, seis:6, siete:7, ocho:8, nueve:9, diez:10,
  once:11, doce:12, trece:13, catorce:14, quince:15, dieciseis:16, diecisiete:17, dieciocho:18, diecinueve:19, veinte:20, treinta:30 };
function spNorm(s){
  return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9\u00f1\s]/g, ' ').split(/\s+/).filter(Boolean)
    .map(w => w in SP_NUMBERS ? String(SP_NUMBERS[w]) : w);   // recognisers often return digits: "a las 7"
}
function spCompare(target, heard){
  const want = spNorm(target);
  const got = spNorm(heard);
  const pool = got.slice();
  const marks = want.map(w => {
    const k = pool.indexOf(w);
    if(k >= 0){ pool.splice(k, 1); return true; }
    return false;
  });
  const hits = marks.filter(Boolean).length;
  return { marks, score: want.length ? hits / want.length : 0, words: target.split(/\s+/) };
}
function spRecognizer(){
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}
// Listens once in Spanish and calls onResult(transcript) or onError(message).
function spListen(btn, onResult, onError){
  const SR = spRecognizer();
  if(!SR){ onError('This browser cannot listen. Try Safari or Chrome.'); return; }
  spStop();
  const rec = spRec = new SR();
  rec.lang = 'es-ES';
  rec.interimResults = false;
  rec.maxAlternatives = 3;
  let got = false;
  btn.classList.add('listening');
  btn.textContent = '🎙️ Listening… speak now';
  btn.setAttribute('aria-pressed', 'true');
  const finish = () => { btn.classList.remove('listening'); btn.setAttribute('aria-pressed', 'false'); if(spRec === rec) spRec = null; };
  rec.onresult = e => {
    got = true;
    const alts = Array.from(e.results[0]).map(a => a.transcript);
    finish(); onResult(alts);
  };
  rec.onerror = e => {
    finish();
    const m = { 'not-allowed': 'Microphone blocked. Allow the mic in your browser settings and try again.',
                'no-speech': 'I did not hear anything. Tap and speak straight away.',
                'audio-capture': 'No microphone found.', 'network': 'Speech service unavailable right now.' };
    onError(m[e.error] || 'Could not listen (' + e.error + '). Try again.');
  };
  rec.onend = () => { finish(); if(!got) onError(null); };
  try{ rec.start(); }catch(err){ finish(); onError('Could not start the microphone.'); }
}

function renderSpanishPhrases(){
  title.textContent = 'Español — Frases';
  content.className = '';
  if(!spTopic){ spRenderTopics(); return; }
  if(spDone){ spRenderEnd(); return; }
  spRenderCard();
}

function spRenderTopics(){
  subtitle.textContent = '100 phrases in ten topics. Listen, read, then say each one out loud.';
  const s = spState();
  const heard = s.heard || {}, said = s.said || {};
  const total = SPANISH_PHRASES.phrases.length;
  const nHeard = Object.keys(heard).length;
  const nSaid = Object.values(said).filter(v => v >= 0.8).length;
  let h = '<div class="sp-wrap">';
  if(s.last && s.last.topic){
    const t = spTopics().find(t => t.key === s.last.topic);
    const list = spTopicPhrases(s.last.topic);
    const k = Math.max(0, list.findIndex(p => p.id === s.last.id));
    if(t){
      h += '<button class="sp-continue" id="spContinue">';
      h += '<span style="font-size:30px">' + t.icon + '</span><span><span class="big">▶ Continue · ' + escapeHtml(t.title) + '</span><br>';
      h += '<span class="small">Phrase ' + (k + 1) + ' of ' + list.length + ' · ' + escapeHtml(t.english) + '</span></span><span class="go">→</span></button>';
    }
  }
  h += '<div><div class="sp-overall"><span>🎧 ' + nHeard + ' / ' + total + ' heard</span><span>🎤 ' + nSaid + ' said well</span></div>';
  h += '<div class="sp-bar" style="margin-top:6px"><div style="width:' + Math.round(nHeard / total * 100) + '%"></div></div></div>';
  h += '<div class="sp-topics">';
  spTopics().forEach((t, i) => {
    const list = spTopicPhrases(t.key);
    const th = list.filter(p => heard[p.id]).length;
    const ts = list.filter(p => (said[p.id] || 0) >= 0.8).length;
    h += '<button class="sp-topic' + (th === list.length ? ' done' : '') + '" data-topic="' + t.key + '">';
    h += '<span class="ic">' + t.icon + '</span>';
    h += '<span class="n">' + (th === list.length ? '✓ ' : '') + 'TOPIC ' + (i + 1) + '</span>';
    h += '<span class="t" lang="es">' + escapeHtml(t.title) + '</span>';
    h += '<span class="e">' + escapeHtml(t.english) + '</span>';
    h += '<span class="mini"><span class="sp-bar"><div style="width:' + Math.round(th / list.length * 100) + '%"></div></span>' + th + '/' + list.length + ' heard · ' + ts + ' said</span>';
    h += '</button>';
  });
  h += '</div></div>';
  content.innerHTML = h;
  const open = (key, idx) => { spTopic = key; spIndex = idx; spDone = false; renderSpanishPhrases(); window.scrollTo({top:0, behavior:'smooth'}); };
  content.querySelectorAll('.sp-topic').forEach(b => b.onclick = () => {
    const key = b.dataset.topic;
    const pos = (s.pos || {})[key] || 0;
    open(key, pos < spTopicPhrases(key).length ? pos : 0);
  });
  const c = document.getElementById('spContinue');
  if(c) c.onclick = () => {
    const list = spTopicPhrases(s.last.topic);
    open(s.last.topic, Math.max(0, list.findIndex(p => p.id === s.last.id)));
  };
}

function spRenderCard(){
  spStop();
  const t = spTopics().find(t => t.key === spTopic);
  const list = spTopicPhrases(spTopic);
  if(spIndex < 0) spIndex = 0;
  if(spIndex >= list.length) spIndex = list.length - 1;
  const p = list[spIndex];
  const n = spIndex + 1;
  subtitle.textContent = t.english + ' · phrase ' + n + ' of ' + list.length;
  spSave(s => { s.last = { topic:spTopic, id:p.id }; s.pos[spTopic] = spIndex; });
  const st = spState();
  const canMic = !!spRecognizer();

  let h = '<div class="sp-wrap">';
  h += '<div class="sp-top"><div class="sp-topic-name">' + t.icon + ' <span lang="es">' + escapeHtml(t.title) + '</span> <span>· ' + escapeHtml(t.english) + '</span></div>';
  h += '<label class="sp-pill" style="cursor:pointer"><input type="checkbox" id="spListenFirst"' + (spListenFirst ? ' checked' : '') + ' style="margin:0 6px 0 0;vertical-align:-1px">👂 Listen first</label></div>';
  h += '<div class="sp-dots" role="list" aria-label="Phrases in this topic">';
  list.forEach((q, i) => {
    const cls = (i === spIndex ? ' cur' : '') + ((st.said || {})[q.id] >= 0.8 ? ' said' : (st.heard || {})[q.id] ? ' heard' : '');
    h += '<button class="sp-dot' + cls + '" data-i="' + i + '" role="listitem" aria-label="Phrase ' + (i + 1) + (i === spIndex ? ', current' : '') + '"' + (i === spIndex ? ' aria-current="true"' : '') + '></button>';
  });
  h += '</div>';

  h += '<article class="sp-card" aria-live="polite">';
  h += '<div class="sp-pos">' + n + ' of ' + list.length + '</div>';
  h += '<p class="sp-es' + (spListenFirst ? ' hidden-text' : '') + '" lang="es" id="spEs">' + escapeHtml(p.spanish) + '</p>';
  if(spListenFirst) h += '<button class="sp-reveal-es" id="spShowEs">👁 Show the Spanish</button>';
  h += '<div class="sp-actions">';
  h += '<button class="sp-play" id="spPlay" aria-label="Play Spanish audio">▶ Play Spanish</button>';
  h += '<button class="sp-toggle" id="spToggle" aria-expanded="false" aria-controls="spEn">👀 Show English</button>';
  h += '</div>';
  h += '<p class="sp-en" lang="en" id="spEn" hidden>' + escapeHtml(p.english) + '</p>';
  h += '<div class="sp-status" id="spStatus" role="status"></div>';

  h += '<div class="sp-turn"><h4>🗣️ Your turn</h4>';
  h += '<p>Say it out loud' + (canMic ? ', then let the mic check you.' : '. Copy the rhythm of the recording.') + '</p>';
  if(canMic) h += '<button class="sp-mic" id="spMic" aria-pressed="false">🎤 Check my Spanish</button>';
  const best = (st.said || {})[p.id];
  h += '<div id="spResult">' + (best >= 0.8 ? '<div class="sp-result good">✅ You have already said this one well (' + Math.round(best * 100) + '% match). Say it again for practice!</div>' : '') + '</div>';
  h += '</div>';

  h += '<div class="sp-nav"><button id="spPrev"' + (spIndex === 0 ? ' disabled' : '') + '>← Previous</button>';
  h += '<button id="spNext" class="primary">' + (n === list.length ? 'Finish set ✓' : 'Next →') + '</button></div>';
  h += '</article>';
  h += '<div class="sp-kbd">Keyboard: ← → to move between phrases</div>';
  h += '<div style="text-align:center"><button class="sp-btn ghost" id="spBack" style="display:inline-flex">☰ All topics</button></div>';
  h += '</div>';
  content.innerHTML = h;

  const playBtn = document.getElementById('spPlay');
  const status = document.getElementById('spStatus');
  const setState = kind => {
    playBtn.className = 'sp-play' + (kind === 'playing' ? ' playing' : kind === 'loading' ? ' loading' : kind === 'failed' ? ' failed' : '');
    playBtn.textContent = kind === 'loading' ? '… Loading' : kind === 'playing' ? '🔊 Playing' : kind === 'failed' ? '⚠️ Audio failed' : '🔁 Play again';
    if(kind === 'playing'){
      status.innerHTML = '';
      spSave(s => { s.heard[p.id] = 1; });
      document.querySelector('.sp-dot.cur').classList.add('heard');
    }
    if(kind === 'failed'){
      status.innerHTML = '<span>The audio did not load. You can still read both texts.</span><button id="spRetry">↻ Try again</button>';
      document.getElementById('spRetry').onclick = () => spPlay(p, setState);
    }
  };
  playBtn.onclick = () => spPlay(p, setState);

  const toggle = document.getElementById('spToggle');
  const en = document.getElementById('spEn');
  toggle.onclick = () => {
    const open = toggle.getAttribute('aria-expanded') !== 'true';
    toggle.setAttribute('aria-expanded', String(open));
    en.hidden = !open;
    toggle.textContent = open ? '🙈 Hide English' : '👀 Show English';
  };
  const showEs = document.getElementById('spShowEs');
  if(showEs) showEs.onclick = () => { document.getElementById('spEs').classList.remove('hidden-text'); showEs.remove(); };
  document.getElementById('spListenFirst').onchange = e => { spListenFirst = e.target.checked; spRenderCard(); };

  const mic = document.getElementById('spMic');
  if(mic) mic.onclick = () => {
    const out = document.getElementById('spResult');
    out.innerHTML = '';
    spListen(mic, alts => {
      mic.textContent = '🎤 Try again';
      let bestR = null;
      alts.forEach(a => { const r = spCompare(p.spanish, a); if(!bestR || r.score > bestR.score) bestR = Object.assign(r, { heard:a }); });
      const pct = Math.round(bestR.score * 100);
      const cls = bestR.score >= 0.8 ? 'good' : bestR.score >= 0.5 ? 'ok' : 'bad';
      const head = bestR.score >= 0.8 ? '✅ ¡Muy bien! ' + pct + '% match' : bestR.score >= 0.5 ? '👍 Nearly — ' + pct + '% match. Listen again and try once more.' : '🔁 ' + pct + '% match. Play it again and copy the sounds.';
      let r = '<div class="sp-result ' + cls + '"><b>' + head + '</b><div style="margin-top:6px" lang="es">';
      r += bestR.words.map((w, i) => '<span class="w ' + (bestR.marks[i] ? 'hit' : 'miss') + '">' + escapeHtml(w) + '</span>').join(' ');
      r += '</div><span class="heard" lang="es">I heard: “' + escapeHtml(bestR.heard) + '”</span></div>';
      out.innerHTML = r;
      spSave(s => { s.said[p.id] = Math.max(s.said[p.id] || 0, bestR.score); });
      if(bestR.score >= 0.8){ const d = document.querySelector('.sp-dot.cur'); d.classList.add('said'); }
    }, msg => {
      mic.textContent = '🎤 Check my Spanish';
      if(msg) out.innerHTML = '<div class="sp-result bad">' + escapeHtml(msg) + '</div>';
    });
  };

  const go = i => { spIndex = i; spRenderCard(); window.scrollTo({top:0, behavior:'smooth'}); };
  document.getElementById('spPrev').onclick = () => { if(spIndex > 0) go(spIndex - 1); };
  document.getElementById('spNext').onclick = () => {
    if(spIndex + 1 < list.length) go(spIndex + 1);
    else { spDone = true; spSave(s => { s.pos[spTopic] = 0; }); renderSpanishPhrases(); window.scrollTo({top:0, behavior:'smooth'}); }
  };
  content.querySelectorAll('.sp-dot').forEach(d => d.onclick = () => go(+d.dataset.i));
  document.getElementById('spBack').onclick = () => { spTopic = null; renderSpanishPhrases(); };
}

function spRenderEnd(){
  spStop();
  const t = spTopics().find(t => t.key === spTopic);
  const list = spTopicPhrases(spTopic);
  const st = spState();
  const th = list.filter(p => (st.heard || {})[p.id]).length;
  const ts = list.filter(p => ((st.said || {})[p.id] || 0) >= 0.8).length;
  const ti = spTopics().indexOf(t);
  const next = spTopics()[ti + 1];
  subtitle.textContent = t.english + ' · set complete';
  let h = '<div class="sp-wrap"><article class="sp-card sp-end">';
  h += '<div class="trophy">' + (ts === list.length ? '🏆' : '🎉') + '</div>';
  h += '<h3 lang="es">¡Muy bien!</h3>';
  h += '<div>You finished <b lang="es">' + escapeHtml(t.title) + '</b> · ' + escapeHtml(t.english) + '</div>';
  h += '<div class="stats"><span class="sp-pill">🎧 ' + th + '/' + list.length + ' heard</span><span class="sp-pill">🎤 ' + ts + '/' + list.length + ' said well</span></div>';
  h += '<div class="sp-oral"><h4>🗣️ Oral challenge · Say your own sentence</h4><p>' + t.oralPrompt + '</p>';
  if(spRecognizer()) h += '<button class="sp-mic" id="spOralMic" aria-pressed="false">🎤 Say your new sentence</button><div id="spOralOut"></div>';
  h += '</div>';
  h += '<div class="sp-actions"><button class="sp-btn" id="spAgain">🔁 Practise again</button>';
  if(next) h += '<button class="sp-btn" id="spNextTopic">' + next.icon + ' Next topic →</button>';
  h += '<button class="sp-btn ghost' + (next ? ' full' : '') + '" id="spTopics">☰ Back to topics</button></div>';
  h += '</article></div>';
  content.innerHTML = h;
  document.getElementById('spAgain').onclick = () => { spDone = false; spIndex = 0; renderSpanishPhrases(); };
  document.getElementById('spTopics').onclick = () => { spTopic = null; spDone = false; renderSpanishPhrases(); };
  const nt = document.getElementById('spNextTopic');
  if(nt) nt.onclick = () => { spTopic = next.key; spIndex = 0; spDone = false; renderSpanishPhrases(); window.scrollTo({top:0, behavior:'smooth'}); };
  const om = document.getElementById('spOralMic');
  if(om) om.onclick = () => {
    const out = document.getElementById('spOralOut');
    out.innerHTML = '';
    spListen(om, alts => {
      om.textContent = '🎤 Say another one';
      out.innerHTML = '<div class="sp-result good" style="margin-top:8px">🗣️ I heard: <b lang="es">“' + escapeHtml(alts[0]) + '”</b><span class="heard">Does it say what you meant? Try changing another detail.</span></div>';
    }, msg => {
      om.textContent = '🎤 Say your new sentence';
      if(msg) out.innerHTML = '<div class="sp-result bad" style="margin-top:8px">' + escapeHtml(msg) + '</div>';
    });
  };
}

document.addEventListener('keydown', e => {
  if(active !== 'Spanish' || activeView !== 'spanish-phrases' || !spTopic || spDone) return;
  if(e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
  if(e.key === 'ArrowRight'){ const b = document.getElementById('spNext'); if(b){ e.preventDefault(); b.click(); } }
  else if(e.key === 'ArrowLeft'){ const b = document.getElementById('spPrev'); if(b && !b.disabled){ e.preventDefault(); b.click(); } }
});

function renderSpanishVerbs(){
  title.textContent = 'Español — 50 Verbos';
  subtitle.textContent = 'La tarjeta muestra el presente por defecto.';
  content.className = 'grid';
  content.innerHTML = '';
  SPANISH_VERBS.forEach((v, i) => content.appendChild(
    buildCard(v, i+1, {pastLabel:'Pretérito', futureLabel:'Futuro', presentLabel:'Presente', verbField:'es', ttsLang:'es'})
  ));
}

function buildCard(v, n, opts){
  opts = opts || {};
  const pastLabel  = opts.pastLabel    || 'Past · Aimsir Chaite';
  const futLabel   = opts.futureLabel  || 'Future · Aimsir Fháistineach';
  const presLabel  = opts.presentLabel || 'Present';
  const verbField  = opts.verbField    || 'ga';
  const ttsLang    = opts.ttsLang      || 'ga';
  const stage = document.createElement('div');
  stage.className = 'stage';
  stage.innerHTML = `
    <div class="reveal past"><span class="badge">◀ ${pastLabel}</span></div>
    <div class="reveal future"><span class="badge">${futLabel} ▶</span></div>
    <article class="card" data-past-label="${pastLabel}" data-fut-label="${futLabel}" data-pres-label="${presLabel}">
      <div class="top">
        <div class="verb"><b>${v[verbField]}</b> · ${v.en}</div>
        <span class="num">#${n}</span>
      </div>
      <div class="icon">${v.icon}</div>
      <div class="sentence" data-present="${v.present}" data-past="${v.past}" data-future="${v.future}">${v.present}</div>
      <div class="tense">
        <span class="pill" data-pill>Present</span>
        <span class="arrows">← future · past →</span>
      </div>
      <div class="card-actions">
        <button type="button" class="reset-btn" data-reset>Back to present</button>
        <button type="button" class="tts-btn" data-tts title="Listen">🔊</button>
      </div>
    </article>`;
  const ttsBtn = stage.querySelector('[data-tts]');
  ttsBtn.addEventListener('click', e => {
    e.stopPropagation();
    const sentence = stage.querySelector('.sentence');
    const text = sentence.textContent.trim();
    if(!text) return;
    ttsBtn.classList.add('loading');
    if(ttsLang === 'ga'){
      let basePath = window.location.pathname;
      if(basePath.endsWith('/index.html')) basePath = basePath.slice(0, -'index.html'.length);
      else if(!basePath.endsWith('/')) basePath += '/';
      const url = new URL(basePath + 'tts', window.location.origin);
      url.searchParams.set('lang', 'ga');
      url.searchParams.set('text', text);
      const audio = new Audio(url.toString());
      audio.addEventListener('playing', () => ttsBtn.classList.remove('loading'), {once:true});
      audio.addEventListener('ended', () => ttsBtn.classList.remove('loading'), {once:true});
      audio.addEventListener('error', () => { ttsBtn.classList.remove('loading'); alert('Irish speech is unavailable right now.'); }, {once:true});
      const playPromise = audio.play();
      if(playPromise) playPromise.catch(() => {
        ttsBtn.classList.remove('loading');
        alert('Tap the speech button again to play Irish audio.');
      });
      return;
    }
    if(!window.speechSynthesis){
      ttsBtn.classList.remove('loading');
      return;
    }
    const bcp = 'es-ES';
    speechSynthesis.cancel();
    function doSpeak(voices){
      const utt = new SpeechSynthesisUtterance(text);
      utt.lang = bcp;
      const prefix = bcp.split('-')[0].toLowerCase();
      const match = voices.find(v => v.lang.toLowerCase().startsWith(prefix));
      if(match) utt.voice = match;
      utt.onend = () => ttsBtn.classList.remove('loading');
      utt.onerror = () => ttsBtn.classList.remove('loading');
      speechSynthesis.speak(utt);
    }
    const voices = speechSynthesis.getVoices();
    if(voices.length){ doSpeak(voices); }
    else{
      speechSynthesis.addEventListener('voiceschanged', () => doSpeak(speechSynthesis.getVoices()), {once:true});
      setTimeout(() => { if(ttsBtn.classList.contains('loading')) doSpeak(speechSynthesis.getVoices()); }, 600);
    }
  });
  attachSwipe(stage);
  return stage;
}

function attachSwipe(stage){
  const card = stage.querySelector('.card');
  const sentence = stage.querySelector('.sentence');
  const pill = stage.querySelector('[data-pill]');
  const resetBtn = stage.querySelector('[data-reset]');
  const pastLayer = stage.querySelector('.reveal.past');
  const futureLayer = stage.querySelector('.reveal.future');

  let startX=0, dx=0, dragging=false, locked=null;
  let currentTense = 'present';
  const THRESHOLD = 70;

  function setTense(t){
    const pastLabel = card.dataset.pastLabel;
    const futLabel  = card.dataset.futLabel;
    const presLabel = card.dataset.presLabel;
    currentTense = t;
    if(t==='past'){
      sentence.textContent = sentence.dataset.past;
      pill.textContent = pastLabel;
      pill.className='pill past';
    } else if(t==='future'){
      sentence.textContent = sentence.dataset.future;
      pill.textContent = futLabel;
      pill.className='pill future';
    } else {
      sentence.textContent = sentence.dataset.present;
      pill.textContent = presLabel;
      pill.className='pill';
    }
    const canReset = t !== 'present';
    resetBtn.disabled = !canReset;
    resetBtn.classList.toggle('active', canReset);
  }

  function onDown(e){
    dragging = true; locked = null;
    startX = (e.touches ? e.touches[0].clientX : e.clientX);
    dx = 0;
    card.classList.add('dragging');
  }
  function onMove(e){
    if(!dragging) return;
    const x = (e.touches ? e.touches[0].clientX : e.clientX);
    const ny = (e.touches ? e.touches[0].clientY : e.clientY);
    dx = x - startX;
    if(locked === null && Math.abs(dx) > 6){ locked = 'x'; }
    if(locked !== 'x') return;
    if(e.cancelable) e.preventDefault();
    card.style.transform = `translateX(${dx}px) rotate(${dx*0.03}deg)`;
    const p = Math.min(Math.abs(dx)/THRESHOLD, 1);
    if(dx > 0){ pastLayer.style.opacity = p; futureLayer.style.opacity = 0; }
    else if(dx < 0){ futureLayer.style.opacity = p; pastLayer.style.opacity = 0; }
    else { pastLayer.style.opacity = 0; futureLayer.style.opacity = 0; }
  }
  function onUp(){
    if(!dragging) return;
    dragging = false;
    card.classList.remove('dragging');
    const w = stage.clientWidth;
    if(dx > THRESHOLD){
      // Slide right -> past
      card.style.transform = `translateX(${w}px) rotate(8deg)`;
      setTimeout(()=>{
        setTense('past');
        card.style.transition='none';
        card.style.transform = `translateX(-${w}px) rotate(-8deg)`;
        requestAnimationFrame(()=>{
          card.style.transition='';
          card.style.transform = 'translateX(0) rotate(0)';
          pastLayer.style.opacity = 0;
        });
      }, 220);
    } else if(dx < -THRESHOLD){
      // Slide left -> future
      card.style.transform = `translateX(-${w}px) rotate(-8deg)`;
      setTimeout(()=>{
        setTense('future');
        card.style.transition='none';
        card.style.transform = `translateX(${w}px) rotate(8deg)`;
        requestAnimationFrame(()=>{
          card.style.transition='';
          card.style.transform = 'translateX(0) rotate(0)';
          futureLayer.style.opacity = 0;
        });
      }, 220);
    } else if(currentTense !== 'present' && Math.abs(dx) > 16){
      // Short swipe back toward center restores the present tense
      setTense('present');
      card.style.transform = 'translateX(0) rotate(0)';
      pastLayer.style.opacity = 0;
      futureLayer.style.opacity = 0;
    } else {
      card.style.transform = 'translateX(0) rotate(0)';
      pastLayer.style.opacity = 0;
      futureLayer.style.opacity = 0;
    }
    dx = 0;
  }

  card.addEventListener('mousedown', onDown);
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
  card.addEventListener('touchstart', onDown, {passive:true});
  card.addEventListener('touchmove', onMove, {passive:false});
  card.addEventListener('touchend', onUp);

  resetBtn.addEventListener('click', e => {
    e.stopPropagation();
    setTense('present');
    card.style.transform = 'translateX(0) rotate(0)';
    pastLayer.style.opacity = 0;
    futureLayer.style.opacity = 0;
  });
  setTense('present');
  card.addEventListener('dblclick', ()=> setTense('present'));
}

renderTabs();
renderContent();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed_url = urlparse(self.path)
        request_path = parsed_url.path

        if request_path in ("/", "/index.html"):
            html = (
                INDEX_HTML
                .replace("__SUBJECTS__", json.dumps(SUBJECTS))
                .replace("__BUILD_ID__", _page_build())
                .replace("__IRISH_WOTD__", json.dumps(_wotd_payload(), ensure_ascii=False))
                .replace("__VERBS__", json.dumps(VERBS, ensure_ascii=False))
                .replace("__SPANISH_VERBS__", json.dumps(SPANISH_VERBS, ensure_ascii=False))
                .replace("__SPANISH_PHRASES__", json.dumps(_spanish_phrases_payload(), ensure_ascii=False))
              .replace("__BIOLOGY_MICRO_IMAGES__", json.dumps(BIOLOGY_MICRO_IMAGES, ensure_ascii=False))
              .replace("__PAST_PAPERS__", json.dumps(PAST_PAPERS, ensure_ascii=False))
            )
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        if request_path == "/version":
            self._send(200, json.dumps({"build": _page_build()}).encode("utf-8"), "application/json")
            return
        if request_path == "/api/verbs":
            self._send(
                200,
                json.dumps(VERBS, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return
        if request_path == "/tts":
            qs = parse_qs(parsed_url.query)
            text = qs.get("text", [""])[0].strip()
            lang = qs.get("lang", ["ga"])[0]
            if lang not in ("ga", "es"):
                lang = "ga"
            if not text:
                self._send(400, b"Missing text", "text/plain")
                return
            if lang == "ga":
                params = urlencode({"input": text, "voice": "ga_CO_snc_piper", "normalise": "true"})
                try:
                    req = Request(
                        "https://synthesis.abair.ie/api/synthesise?" + params,
                        headers={
                            "User-Agent": "Mozilla/5.0",
                            "Referer": "https://www.abair.ie/synthesis",
                        },
                    )
                    with urlopen(req, timeout=20, context=ssl._create_unverified_context()) as resp:
                        payload = json.loads(resp.read().decode("utf-8"))
                    data = base64.b64decode(payload["audioContent"])
                except Exception as exc:
                    self._send(502, ("Irish TTS failed: " + str(exc)).encode("utf-8"), "text/plain")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(data)
                return
            if not _TTS_AVAILABLE:
                self._send(503, b"gTTS not installed", "text/plain")
                return
            buf = io.BytesIO()
            _gTTS(text=text, lang=lang).write_to_fp(buf)
            data = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(data)
            return
        # Serve static files from subject subfolders
        safe = request_path.lstrip("/")
        if safe.startswith("irish/wotd/"):  # future words stay hidden
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        # Only allow alphanumeric, dash, underscore, dot, slash
        import re as _re
        if _re.match(r'^[a-zA-Z0-9_\-]+(?:/[a-zA-Z0-9_\-\.]+){1,2}$', safe):
            fpath = os.path.join(STATIC_BASE, safe)
            if os.path.isfile(fpath):
                ctype, _ = mimetypes.guess_type(fpath)
                ctype = ctype or "application/octet-stream"
                file_size = os.path.getsize(fpath)
                range_header = self.headers.get("Range")
                if range_header:
                    m = _re.match(r'bytes=(\d+)-(\d*)', range_header)
                    if m:
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else file_size - 1
                        end = min(end, file_size - 1)
                        length = end - start + 1
                        with open(fpath, "rb") as f:
                            f.seek(start)
                            data = f.read(length)
                        self.send_response(206)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(length))
                        self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                with open(fpath, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(file_size))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
        self._send(404, b"Not found", "text/plain; charset=utf-8")

    def log_message(self, fmt: str, *args) -> None:  # quieter logs
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))


def main() -> None:
    server = ThreadingHTTPServer((os.environ.get("HOST", "127.0.0.1"), PORT), Handler)
    print(f"Léann study app running at http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
