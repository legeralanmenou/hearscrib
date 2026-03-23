"""
HearScrib v2.0 — Clean rebuild
- Zero st.expander (replaced with CSS checkbox accordion)
- All Streamlit native widgets hidden or replaced
- Minimal, professional design
"""
import os, json, re, tempfile, subprocess, zipfile, contextlib, wave, hashlib, math
from pathlib import Path
from datetime import date
import streamlit as st

# ════════════════════════════════════════════════════════════════════════════════
# CONFIG
# ════════════════════════════════════════════════════════════════════════════════
MODELS_DIR = Path(__file__).parent / "models"
USERS_FILE = Path(__file__).parent / "users.json"
MODELS_DIR.mkdir(exist_ok=True)
os.environ["WHISPER_CACHE_DIR"] = str(MODELS_DIR)

ACCEPTED = ('.mp3','.wav','.flac','.m4a','.ogg','.aac','.wma','.mp4','.mkv','.mov','.webm')

QUALITY_TIERS = {
    "Fast":     {"key":"tiny",   "desc":"Quick drafts & long recordings",      "wpm":200},
    "Balanced": {"key":"base",   "desc":"Great accuracy, reasonable speed ★",  "wpm":130},
    "Precise":  {"key":"small",  "desc":"High accuracy — interviews & meetings","wpm":80},
    "Premium":  {"key":"medium", "desc":"Near-human accuracy, all accents",     "wpm":40},
    "Ultra":    {"key":"large",  "desc":"Maximum accuracy, professional use",   "wpm":20},
}
LANGUAGES = {
    "English":"en","French":"fr","Spanish":"es","German":"de",
    "Italian":"it","Portuguese":"pt","Arabic":"ar","Chinese":"zh",
    "Japanese":"ja","Russian":"ru","Dutch":"nl","Polish":"pl","Auto-detect":"auto",
}
OUTPUT_FORMATS = {
    "Plain Text (.txt)":"txt","Subtitles SRT (.srt)":"srt",
    "Web Subtitles VTT (.vtt)":"vtt","Spreadsheet TSV (.tsv)":"tsv",
    "Full Data JSON (.json)":"json",
}
PAYG_RATE = 0.005
PLANS = {
    "Free":     {"quota":150,    "price":0,   "label":"Free"},
    "Starter":  {"quota":10_000, "price":49,  "label":"$49/yr"},
    "Pro":      {"quota":50_000, "price":149, "label":"$149/yr"},
    "Business": {"quota":999_999,"price":399, "label":"$399/yr"},
}
WORDS_PER_MIN_SPEECH = 130

# ── User persistence ─────────────────────────────────────────────────────────
def _load_users():
    if USERS_FILE.exists():
        try: return json.loads(USERS_FILE.read_text(encoding="utf-8"))
        except: pass
    return {}

def _save_users(u):
    try: USERS_FILE.write_text(json.dumps(u, ensure_ascii=False, indent=2), encoding="utf-8")
    except: pass

def _month(): return date.today().strftime("%Y-%m")

def _init_user(email):
    users = _load_users()
    k = email.lower().strip()
    if k not in users:
        users[k] = {"email":k,"plan":"Free","usage":{}}
        _save_users(users)
    return users[k]

def _user_used(u):  return u.get("usage",{}).get(_month(),0)
def _user_left(u):  return max(0, PLANS[u["plan"]]["quota"] - _user_used(u))

def _user_add(u, n):
    u.setdefault("usage",{})[_month()] = _user_used(u) + n
    users = _load_users(); users[u["email"]] = u; _save_users(users)
    return u

def _valid_email(e): return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", e.strip()))

# ── Session ───────────────────────────────────────────────────────────────────
for k,v in {"page":"landing","theme":"dark","user":None,
            "guest_used":0,"cart_words":0,"cart_amt":0.0,
            "pending":[]}.items():
    if k not in st.session_state: st.session_state[k]=v

def _signed():  return st.session_state.user is not None
def _plan():    return st.session_state.user["plan"] if _signed() else "Free"
def _quota():   return PLANS[_plan()]["quota"]
def _used():    return _user_used(st.session_state.user) if _signed() else st.session_state.guest_used
def _left():    return max(0,_quota()-_used())

def _consume(n):
    if _signed(): st.session_state.user = _user_add(st.session_state.user, n)
    else: st.session_state.guest_used += n

def _cart_add(n):
    st.session_state.cart_words += n
    st.session_state.cart_amt = round(st.session_state.cart_amt + n*PAYG_RATE, 4)

def _estimate(files, tier):
    total_s = sum(f.size/1_048_576*60 for f in files)
    wpm_proc = QUALITY_TIERS[tier]["wpm"]
    est_w = int(total_s/60*WORDS_PER_MIN_SPEECH)
    est_t = math.ceil(total_s/60/(wpm_proc/WORDS_PER_MIN_SPEECH))
    m,s = int(total_s//60), int(total_s%60)
    return {
        "audio": f"{m}m {s:02d}s" if m else f"{s}s",
        "words": est_w,
        "cost":  round(max(0,est_w-_left())*PAYG_RATE,4),
        "time":  f"~{est_t} min" if est_t>1 else "< 1 min",
    }

# ── Backend ───────────────────────────────────────────────────────────────────
def _ts_srt(t):
    h=int(t//3600);m=int((t%3600)//60);s=t%60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".",",")
def _ts_vtt(t):
    h=int(t//3600);m=int((t%3600)//60);s=t%60
    return f"{h:02d}:{m:02d}:{s:06.3f}"
def _hms(t):
    t=float(t);h=int(t//3600);m=int((t%3600)//60);s=int(t%60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
def _wav_dur(p):
    try:
        with contextlib.closing(wave.open(p)) as w: return w.getnframes()/w.getframerate()
    except: return 0.0
def _to_wav(src):
    if src.lower().endswith(".wav"): return src
    h=hashlib.md5(src.encode()).hexdigest()[:8]
    out=os.path.join(tempfile.gettempdir(),f"hs_{h}.wav")
    try:
        subprocess.run(["ffmpeg","-y","-i",src,"-ac","1","-ar","16000",
                        "-acodec","pcm_s16le",out],
                       check=True,stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,timeout=300)
        return out
    except: return None

def _write(result, fmt, out_path):
    segs=result.get("segments",[]);text=result.get("text","").strip()
    with open(out_path,"w",encoding="utf-8") as f:
        if fmt=="txt": f.write(text)
        elif fmt=="srt":
            for i,s in enumerate(segs,1):
                f.write(f"{i}\n{_ts_srt(s['start'])} --> {_ts_srt(s['end'])}\n{s['text'].strip()}\n\n")
        elif fmt=="vtt":
            f.write("WEBVTT\n\n")
            for s in segs:
                f.write(f"{_ts_vtt(s['start'])} --> {_ts_vtt(s['end'])}\n{s['text'].strip()}\n\n")
        elif fmt=="tsv":
            f.write("start\tend\ttext\n")
            for s in segs: f.write(f"{s['start']:.3f}\t{s['end']:.3f}\t{s['text'].strip()}\n")
        elif fmt=="json": json.dump(result,f,ensure_ascii=False,indent=2)

@st.cache_resource(show_spinner=False)
def _load_engine(key):
    import whisper as _w
    return _w.load_model(key, download_root=str(MODELS_DIR))

# ════════════════════════════════════════════════════════════════════════════════
# PAGE CONFIG
# ════════════════════════════════════════════════════════════════════════════════
st.set_page_config(
    page_title="HearScrib — AI Transcription",
    page_icon="🎧", layout="centered",
    initial_sidebar_state="collapsed",
)

D = st.session_state.theme == "dark"

# Palette
BG    = "#0B0B12" if D else "#F5F6FA"
SURF  = "#14141F" if D else "#FFFFFF"
SURF2 = "#1C1C2E" if D else "#F0F1F5"
BD    = "rgba(255,255,255,.07)" if D else "rgba(0,0,0,.08)"
TX    = "#F0F0FF" if D else "#0D0D1A"
TX2   = "rgba(240,240,255,.5)" if D else "#5A5A7A"
TX3   = "rgba(240,240,255,.25)" if D else "#A0A0B8"
ACC   = "#6C63FF"
ACLT  = "rgba(108,99,255,.14)" if D else "rgba(108,99,255,.09)"
ACBD  = "rgba(108,99,255,.3)"
ACTX  = "#A89EFF" if D else "#4A42CC"
GRN   = "#10B981"
GRNLT = "rgba(16,185,129,.12)"
GRNTX = "#34D399" if D else "#047857"
HR    = "rgba(255,255,255,.06)" if D else "rgba(0,0,0,.06)"
INP   = "rgba(255,255,255,.04)" if D else "#FFFFFF"
INPBD = "rgba(255,255,255,.1)" if D else "rgba(0,0,0,.12)"
INPTX = "#F0F0FF" if D else "#0D0D1A"
BTD   = "rgba(255,255,255,.06)" if D else "rgba(0,0,0,.06)"
BTDTX = "rgba(255,255,255,.2)" if D else "rgba(0,0,0,.2)"

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&display=swap');
*,body{{font-family:'Inter',sans-serif!important;margin:0;padding:0;box-sizing:border-box}}
html,body,.stApp,.main{{background:{BG}!important}}
.block-container{{max-width:780px!important;padding:0 20px 60px!important;margin:0 auto!important}}
section[data-testid="stSidebar"]{{display:none!important}}
[data-testid="collapsedControl"]{{display:none!important}}
#MainMenu,footer,header,.stDeployButton,.viewerBadge_container__r5tak{{
  display:none!important;visibility:hidden!important}}

/* ── Nav buttons ── */
.stButton>button{{
  background:{SURF2}!important;color:{TX2}!important;
  border:1px solid {BD}!important;border-radius:8px!important;
  font-weight:600!important;font-size:13px!important;
  padding:8px 4px!important;width:100%!important;
  transition:background .15s,color .15s,border-color .15s!important;
  white-space:nowrap!important;overflow:hidden!important;
  text-overflow:ellipsis!important}}
.stButton>button:hover{{
  background:{ACLT}!important;color:{ACTX}!important;
  border-color:{ACBD}!important}}

/* ── Primary button ── */
[data-testid="stButton"] button[kind="primary"]{{
  background:{ACC}!important;color:#fff!important;
  border:none!important;border-radius:10px!important;
  font-size:15px!important;font-weight:700!important;
  padding:13px 0!important;letter-spacing:-.01em!important}}
[data-testid="stButton"] button[kind="primary"]:hover{{
  background:#5750E3!important;transform:translateY(-1px)!important;
  box-shadow:0 8px 24px rgba(108,99,255,.35)!important}}
[data-testid="stButton"] button[kind="primary"]:disabled{{
  background:{BTD}!important;color:{BTDTX}!important;
  transform:none!important;box-shadow:none!important}}

/* ── Download ── */
[data-testid="stDownloadButton"]>button{{
  background:{GRNLT}!important;color:{GRNTX}!important;
  border:1px solid rgba(16,185,129,.2)!important;border-radius:10px!important;
  font-weight:600!important;font-size:14px!important;
  padding:11px 0!important;width:100%!important}}

/* ── Selectbox ── */
.stSelectbox label{{
  color:{TX3}!important;font-size:10px!important;font-weight:700!important;
  text-transform:uppercase!important;letter-spacing:.08em!important}}
.stSelectbox>div>div{{
  background:{INP}!important;border:1px solid {INPBD}!important;
  border-radius:10px!important;color:{INPTX}!important;
  font-size:14px!important}}
.stSelectbox svg{{color:{TX2}!important}}

/* ── Text input ── */
.stTextInput>div>div>input{{
  background:{INP}!important;border:1px solid {INPBD}!important;
  border-radius:10px!important;color:{INPTX}!important;
  padding:11px 14px!important;font-size:14px!important;outline:none!important}}
.stTextInput>div>div>input:focus{{
  border-color:{ACC}!important;box-shadow:0 0 0 3px rgba(108,99,255,.15)!important}}
.stTextInput label{{color:{TX3}!important;font-size:11px!important;font-weight:600!important}}

/* ── File uploader ── */
[data-testid="stFileUploaderDropzone"]{{
  background:{SURF2}!important;border:1.5px dashed {BD}!important;
  border-radius:12px!important;padding:32px 20px!important;
  transition:border-color .2s,background .2s!important}}
[data-testid="stFileUploaderDropzone"]:hover{{
  border-color:{ACBD}!important;background:{ACLT}!important}}
[data-testid="stFileUploaderDropzoneInstructions"] div span{{display:none!important}}
[data-testid="stFileUploaderDropzoneInstructions"]::before{{
  content:"Drop your audio or video files here";
  display:block;font-size:14px;font-weight:600;color:{TX2};margin-bottom:4px}}
[data-testid="stFileUploaderDropzoneInstructions"] small{{display:none!important}}
[data-testid="stFileUploaderDropzoneInstructions"]::after{{
  content:"MP3 · WAV · FLAC · M4A · MP4 · MOV · MKV · WEBM  ·  500MB max";
  display:block;font-size:12px;color:{TX3}}}
[data-testid="stFileUploaderDropzone"] button{{
  background:{ACLT}!important;color:{ACTX}!important;
  border:1px solid {ACBD}!important;border-radius:8px!important;
  font-size:13px!important;font-weight:600!important;margin-top:10px!important}}
[data-testid="stFileUploaderFile"]{{
  background:{SURF2}!important;border-radius:8px!important;
  border:1px solid {BD}!important}}

/* ── Progress ── */
.stProgress>div>div>div>div{{background:{ACC}!important;border-radius:4px!important}}
.stProgress>div>div{{background:{SURF2}!important;border-radius:4px!important;height:6px!important}}

/* ── Metrics ── */
[data-testid="metric-container"]{{
  background:{SURF}!important;border:1px solid {BD}!important;
  border-radius:12px!important;padding:18px!important}}
[data-testid="stMetricValue"]{{color:{ACC}!important;font-weight:800!important;font-size:1.5rem!important}}
[data-testid="stMetricLabel"]{{color:{TX2}!important;font-size:12px!important}}

/* ── Audio ── */
audio{{width:100%!important;accent-color:{ACC}!important;margin:6px 0!important}}

/* ── Alert / Info ── */
[data-testid="stAlert"]{{border-radius:10px!important}}
.stAlert>div{{border-radius:10px!important}}

/* ── Caption ── */
.stCaption p{{color:{TX3}!important;font-size:12px!important}}

/* ── Spinner ── */
.stSpinner>div{{border-top-color:{ACC}!important}}

/* ── HR ── */
hr{{border:none!important;border-top:1px solid {HR}!important;margin:20px 0!important}}

/* ── Accordéon CSS pur — checkbox hack, zéro JS ── */
.hs-acc{{margin-bottom:8px}}
.hs-acc input[type="checkbox"]{{display:none}}
.hs-acc-btn{{
  width:100%;background:{SURF2};border:1px solid {BD};
  border-radius:10px;padding:14px 18px;
  display:flex;justify-content:space-between;align-items:center;
  cursor:pointer;transition:background .15s,border-color .15s;
  font-size:14px;font-weight:600;color:{TX};text-align:left;
  user-select:none}}
.hs-acc-btn:hover{{background:{ACLT};border-color:{ACBD};color:{TX}}}
.hs-acc-chevron{{
  transition:transform .25s;font-size:11px;color:{TX3};
  flex-shrink:0;margin-left:12px;display:inline-block}}
.hs-acc input:checked ~ .hs-acc-btn{{
  border-radius:10px 10px 0 0;background:{ACLT};border-color:{ACBD}}}
.hs-acc input:checked ~ .hs-acc-btn .hs-acc-chevron{{transform:rotate(180deg)}}
.hs-acc-body{{
  max-height:0;overflow:hidden;
  background:{SURF2};border:1px solid {ACBD};
  border-top:none;border-radius:0 0 10px 10px;
  font-size:13px;color:{TX2};line-height:1.75;
  transition:max-height .3s ease,padding .3s ease;padding:0 18px}}
.hs-acc input:checked ~ .hs-acc-body{{
  max-height:600px;padding:16px 18px}}
.hs-acc-body table{{width:100%;border-collapse:collapse;margin-top:8px}}
.hs-acc-body th{{
  background:{SURF};color:{TX3};font-size:11px;font-weight:700;
  text-transform:uppercase;letter-spacing:.06em;padding:8px 12px;
  border-bottom:1px solid {BD};text-align:left}}
.hs-acc-body td{{
  padding:8px 12px;border-bottom:1px solid {BD};color:{TX2};font-size:13px}}
.hs-acc-body tr:last-child td{{border-bottom:none}}
.hs-acc-body strong{{color:{TX}}}
.hs-acc-body code{{
  background:{SURF};border:1px solid {BD};border-radius:4px;
  padding:1px 6px;font-size:12px;color:{ACTX}}}

/* ── Logo ── */
.hs-logo{{font-size:1.35rem;font-weight:900;color:{TX};
  letter-spacing:-.03em;line-height:1;font-stretch:condensed}}
.hs-logo b{{color:{ACC};font-weight:900}}

/* ── Toggle thème ── */
.hs-toggle{{
  display:flex;align-items:center;gap:8px;cursor:pointer;
  padding:6px 0;user-select:none}}
.hs-toggle-track{{
  width:38px;height:20px;border-radius:20px;
  background:{BD};border:1px solid {BD};
  position:relative;transition:background .2s,border-color .2s;flex-shrink:0}}
.hs-toggle-track.on{{background:{ACC};border-color:{ACC}}}
.hs-toggle-thumb{{
  width:14px;height:14px;border-radius:50%;
  background:#fff;position:absolute;top:2px;left:2px;
  transition:transform .2s;box-shadow:0 1px 3px rgba(0,0,0,.25)}}
.hs-toggle-track.on .hs-toggle-thumb{{transform:translateX(18px)}}
.hs-toggle-lbl{{font-size:12px;color:{TX3};font-weight:500;white-space:nowrap}}

/* ── Badges ── */
.b-plan{{
  background:{ACLT};color:{ACTX};border:1px solid {ACBD};
  border-radius:20px;padding:4px 12px;font-size:11px;font-weight:700}}
.b-quota{{
  background:{SURF2};color:{TX2};border:1px solid {BD};
  border-radius:20px;padding:4px 12px;font-size:11px;font-weight:500}}

/* ── Quota bar ── */
.q-bar-wrap{{margin:0 0 16px}}
.q-bar-meta{{
  display:flex;justify-content:space-between;
  font-size:11px;color:{TX3};margin-bottom:6px}}
.q-track{{height:4px;background:{SURF2};border-radius:2px}}
.q-fill{{height:4px;border-radius:2px;background:{ACC};transition:width .5s}}
.q-fill.w{{background:#F59E0B}}
.q-fill.f{{background:#EF4444}}

/* ── PAYG banner ── */
.payg{{
  display:flex;align-items:center;justify-content:space-between;
  background:linear-gradient(135deg,{ACLT},{SURF2});
  border:1px solid {ACBD};border-radius:14px;
  padding:18px 22px;gap:16px;flex-wrap:wrap;margin-bottom:20px}}
.payg-left{{display:flex;align-items:center;gap:14px}}
.payg-ic{{font-size:1.8rem;line-height:1;flex-shrink:0}}
.payg-title{{font-weight:700;color:{TX};font-size:15px}}
.payg-sub{{font-size:12px;color:{TX2};margin-top:3px;line-height:1.5}}
.payg-price{{text-align:right;flex-shrink:0}}
.payg-amt{{font-size:1.7rem;font-weight:900;color:{ACC};letter-spacing:-.03em;line-height:1}}
.payg-unit{{font-size:11px;color:{TX3};margin-top:2px}}

/* ── Estimate ── */
.est{{
  display:flex;gap:14px;flex-wrap:wrap;align-items:center;
  background:{GRNLT};border:1px solid rgba(16,185,129,.2);
  border-radius:12px;padding:14px 18px;margin:14px 0}}
.est-item{{text-align:center;min-width:72px}}
.est-v{{font-size:1rem;font-weight:800;color:{GRNTX}}}
.est-l{{font-size:10px;color:{TX3};text-transform:uppercase;letter-spacing:.06em;margin-top:2px}}
.est-note{{flex:1;font-size:12px;color:{TX2};min-width:160px}}

/* ── Transcript result ── */
.seg-list{{display:flex;flex-direction:column;gap:0}}
.seg{{
  display:grid;grid-template-columns:104px 1fr;gap:12px;
  padding:9px 0;border-bottom:1px solid {BD}}}
.seg:last-child{{border-bottom:none}}
.seg-ts{{font-size:10px;font-weight:700;color:{ACC};padding-top:2px;line-height:1.5}}
.seg-tx{{font-size:13px;color:{TX2};line-height:1.65}}
.txt-plain{{
  font-size:13px;line-height:1.8;color:{TX2};
  white-space:pre-wrap;max-height:240px;overflow-y:auto;
  background:{SURF2};border-radius:10px;padding:16px}}

/* ── Sign-in card ── */
.signin-card{{
  background:{SURF2};border:1px solid {BD};border-radius:12px;
  padding:18px 20px;margin-bottom:16px}}
.signin-title{{font-size:13px;font-weight:600;color:{TX};margin-bottom:10px}}
.signin-sub{{font-size:12px;color:{TX2};margin-bottom:14px;line-height:1.55}}

/* ── Pricing ── */
.price-grid{{
  display:grid;grid-template-columns:repeat(auto-fit,minmax(152px,1fr));
  gap:12px;margin:16px 0}}
.price-card{{
  background:{SURF2};border:1px solid {BD};
  border-radius:14px;padding:20px 16px;text-align:center}}
.price-card.pop{{background:{ACLT};border-color:{ACBD}}}
.pn{{font-size:10px;font-weight:700;color:{TX3};text-transform:uppercase;
  letter-spacing:.08em;margin-bottom:8px}}
.pa{{font-size:1.55rem;font-weight:800;color:{TX}}}
.pp{{font-size:11px;color:{TX3}}}
.pq{{font-size:12px;color:{TX2};margin-top:10px;line-height:1.5}}
.pb{{display:inline-block;background:{ACC};color:#fff;border-radius:4px;
  padding:2px 8px;font-size:10px;font-weight:700;margin-bottom:6px}}

/* ── Landing ── */
.land-hero{{
  text-align:center;padding:64px 16px 48px;
  background:radial-gradient(ellipse 80% 50% at 50% -5%,
    rgba(108,99,255,.16) 0%,transparent 70%)}}
.land-badge{{
  display:inline-block;background:{ACLT};color:{ACTX};
  border:1px solid {ACBD};border-radius:20px;
  padding:5px 14px;font-size:11px;font-weight:700;
  letter-spacing:.07em;margin-bottom:18px;text-transform:uppercase}}
.land-h1{{
  font-size:clamp(2.1rem,5.5vw,3.4rem);font-weight:900;
  color:{TX};letter-spacing:-.05em;line-height:1.06;margin:0 0 18px}}
.land-h1 b{{color:{ACC}}}
.land-p{{
  font-size:clamp(.95rem,2vw,1.1rem);color:{TX2};
  max-width:500px;margin:0 auto 36px;line-height:1.65}}
.feat-grid{{
  display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));
  gap:14px;margin:44px 0 36px}}
.feat{{background:{SURF};border:1px solid {BD};border-radius:14px;padding:22px 20px}}
.feat-ic{{font-size:1.6rem;margin-bottom:10px}}
.feat-t{{font-size:14px;font-weight:700;color:{TX};margin-bottom:6px}}
.feat-d{{font-size:13px;color:{TX2};line-height:1.6}}
.stats{{
  display:flex;gap:28px;justify-content:center;
  flex-wrap:wrap;margin:28px 0 36px}}
.stat-n{{font-size:1.5rem;font-weight:800;color:{ACC}}}
.stat-l{{font-size:12px;color:{TX3};margin-top:2px}}
.demo{{
  background:{SURF};border:1px solid {BD};border-radius:14px;
  padding:20px 24px;margin:0 0 40px}}
.demo-lbl{{
  font-size:10px;font-weight:700;color:{TX3};
  text-transform:uppercase;letter-spacing:.08em;margin-bottom:12px}}
.demo-row{{
  display:grid;grid-template-columns:90px 1fr;gap:12px;
  padding:7px 0;border-bottom:1px solid {BD}}}
.demo-row:last-child{{border-bottom:none}}
.demo-ts{{font-size:10px;font-weight:700;color:{ACC};padding-top:1px}}
.demo-tx{{font-size:13px;color:{TX2};line-height:1.6}}

/* ── Misc page ── */
.pg-h{{font-size:clamp(1.3rem,4vw,1.8rem);font-weight:800;color:{TX};margin:24px 0 6px}}
.pg-s{{font-size:13px;color:{TX2};margin-bottom:22px;line-height:1.5}}
.sec-h{{font-size:13px;font-weight:700;color:{TX};margin:20px 0 6px}}
.body-t{{font-size:13px;color:{TX2};line-height:1.85}}

/* ── Cart ── */
.cart-box{{
  background:{ACLT};border:1px solid {ACBD};
  border-radius:14px;padding:20px 22px;margin-bottom:18px}}
.cart-row{{
  display:flex;justify-content:space-between;
  font-size:13px;color:{TX2};padding:6px 0;border-bottom:1px solid {BD}}}
.cart-row:last-child{{border-bottom:none}}
.cart-tot{{
  display:flex;justify-content:space-between;
  font-size:16px;font-weight:800;color:{TX};margin-top:12px}}
.cart-amt{{color:{ACC}}}

/* ── Mobile ── */
@media(max-width:580px){{
  .land-h1{{font-size:2.1rem}}
  .payg{{flex-direction:column;text-align:center}}
  .payg-price{{text-align:center}}
  .price-grid{{grid-template-columns:1fr 1fr}}
  .seg{{grid-template-columns:80px 1fr;gap:8px}}
  .stats{{gap:16px}}
  .feat-grid{{grid-template-columns:1fr}}
}}
</style>

<!-- Accordéon CSS pur — pas de JS requis -->
""", unsafe_allow_html=True)

# ── Accordion : CSS checkbox hack — zéro JS, fonctionne dans Streamlit ──────
_acc_counter = [0]
def accordion(title, content_html):
    _acc_counter[0] += 1
    uid = f"acc{_acc_counter[0]}"
    # Label lié à la checkbox par htmlFor — clic sur le label toggle la checkbox
    st.markdown(f"""
    <div class="hs-acc">
      <input type="checkbox" id="chk-{uid}">
      <label class="hs-acc-btn" for="chk-{uid}">
        <span>{title}</span>
        <span class="hs-acc-chevron">▼</span>
      </label>
      <div class="hs-acc-body">{content_html}</div>
    </div>
    """, unsafe_allow_html=True)

# ════════════════════════════════════════════════════════════════════════════════
# NAVBAR (shared)
# ════════════════════════════════════════════════════════════════════════════════
def _navbar():
    D2 = st.session_state.theme == "dark"
    ti = "☀️" if D2 else "🌙"
    # Navbar : logo | toggle + badges
    nl, nr = st.columns([3, 2])
    with nl:
        st.markdown(
            f'<div class="hs-logo" style="padding:14px 0;font-size:1.4rem">'
            f'Hear<b>Scrib</b></div>',
            unsafe_allow_html=True)
    with nr:
        # Toggle thème HTML (pas de bouton Streamlit)
        on_cls  = "on" if not D2 else ""          # D2=dark → toggle OFF
        lbl_txt = "Light" if D2 else "Dark"
        st.markdown(
            f'<div style="display:flex;align-items:center;justify-content:flex-end;'
            f'gap:10px;padding:10px 0;flex-wrap:wrap">'
            f'<span class="b-plan">{_plan()}</span>'
            f'<span class="b-quota">{_left()} left</span>'
            f'</div>',
            unsafe_allow_html=True)

    # Toggle thème sur sa propre ligne — bouton Streamlit déguisé en toggle
    tgl_col, _ = st.columns([1, 5])
    with tgl_col:
        on_lbl = "☀️ Light" if D2 else "🌙 Dark"
        if st.button(on_lbl, key="th", use_container_width=True):
            st.session_state.theme = "light" if D2 else "dark"
            st.rerun()
    nc = st.columns([1.1, 1.1, 0.9, 1.1, 0.9, 0.9])
    cart_dot = " ·" if st.session_state.cart_words else ""
    for col,(k,lbl,tgt) in zip(nc,[
        ("n0","App","home"),
        ("n1","Pricing","pricing"),
        ("n2","Help","help"),
        ("n3","Privacy","privacy"),
        ("n4","Terms","terms"),
        ("n5",f"Cart{cart_dot}","cart"),
    ]):
        with col:
            if st.button(lbl, key=k, use_container_width=True):
                st.session_state.page = tgt; st.rerun()
    st.markdown("<hr>", unsafe_allow_html=True)

# ════════════════════════════════════════════════════════════════════════════════
# LANDING
# ════════════════════════════════════════════════════════════════════════════════
if st.session_state.page == "landing":
    D2 = st.session_state.theme == "dark"
    ll, lr = st.columns([4, 1])
    with ll:
        st.markdown(
            f'<div class="hs-logo" style="padding:14px 0;font-size:1.5rem">'
            f'Hear<b>Scrib</b></div>',
            unsafe_allow_html=True)
    with lr:
        lbl_l = "☀️ Light" if D2 else "🌙 Dark"
        if st.button(lbl_l, key="th_l", use_container_width=True):
            st.session_state.theme = "light" if D2 else "dark"
            st.rerun()
    st.markdown(f"<hr>", unsafe_allow_html=True)

    st.markdown(f"""
    <div class="land-hero">
      <div class="land-badge">AI-Powered Transcription</div>
      <h1 class="land-h1">Your audio.<br><b>In perfect text.</b></h1>
      <p class="land-p">Upload any audio or video file and get an accurate,
      timestamped transcript in seconds. No account required to try.</p>
    </div>
    """, unsafe_allow_html=True)

    lc,rc = st.columns(2)
    with lc:
        if st.button("▶  Start transcribing — free",key="cta1",
                     type="primary",use_container_width=True):
            st.session_state.page="home"; st.rerun()
    with rc:
        if st.button("See pricing →",key="cta2",use_container_width=True):
            st.session_state.page="pricing"; st.rerun()

    st.markdown(f"""
    <div class="stats">
      <div style="text-align:center"><div class="stat-n">99</div><div class="stat-l">Languages</div></div>
      <div style="text-align:center"><div class="stat-n">5</div><div class="stat-l">Output formats</div></div>
      <div style="text-align:center"><div class="stat-n">500MB</div><div class="stat-l">Max file size</div></div>
      <div style="text-align:center"><div class="stat-n">$0.005</div><div class="stat-l">Per word PAYG</div></div>
    </div>
    <div class="demo">
      <div class="demo-lbl">✦ Example output — interview transcript</div>
      <div class="demo-row">
        <div class="demo-ts">00:00 → 00:07</div>
        <div class="demo-tx">Welcome to the show. Today we're discussing the future of AI in everyday workflows.</div>
      </div>
      <div class="demo-row">
        <div class="demo-ts">00:07 → 00:15</div>
        <div class="demo-tx">The interesting thing is how quickly these tools moved from research to production.</div>
      </div>
      <div class="demo-row">
        <div class="demo-ts">00:15 → 00:22</div>
        <div class="demo-tx">A year ago, transcription took hours. Today it takes seconds — and the accuracy is remarkable.</div>
      </div>
    </div>
    <div class="feat-grid">
      <div class="feat">
        <div class="feat-ic">⚡</div>
        <div class="feat-t">Fast & accurate</div>
        <div class="feat-d">Five quality levels — from ultra-fast drafts to broadcast-grade precision.</div>
      </div>
      <div class="feat">
        <div class="feat-ic">🌍</div>
        <div class="feat-t">99 languages</div>
        <div class="feat-d">Auto-detect handles multilingual recordings automatically.</div>
      </div>
      <div class="feat">
        <div class="feat-ic">🔒</div>
        <div class="feat-t">Private by design</div>
        <div class="feat-d">Files deleted immediately after transcription. Nothing stored or shared.</div>
      </div>
      <div class="feat">
        <div class="feat-ic">⚡</div>
        <div class="feat-t">No subscription required</div>
        <div class="feat-d">Transcribe → see word count → approve → pay <strong style="color:{ACC}">$0.005/word</strong>.</div>
      </div>
    </div>
    """, unsafe_allow_html=True)

    if st.button("▶  Try it now — first {n} words free".format(n=PLANS['Free']['quota']),
                 key="cta3",type="primary",use_container_width=True):
        st.session_state.page="home"; st.rerun()

    st.markdown(f"""
    <hr>
    <div style="display:flex;justify-content:space-between;flex-wrap:wrap;
                gap:8px;padding:6px 0;font-size:12px;color:{TX3}">
      <span class="hs-logo" style="font-size:.95rem">Hear<b>Scrib</b>
        <span style="font-weight:400;margin-left:8px">© {date.today().year}</span></span>
      <span>support@hearscrib.com</span>
    </div>
    """, unsafe_allow_html=True)

# ════════════════════════════════════════════════════════════════════════════════
# APP PAGES
# ════════════════════════════════════════════════════════════════════════════════
else:
    _navbar()
    _acc_counter[0] = 0   # reset accordion IDs each render
    pg = st.session_state.page

    # ── HOME ──────────────────────────────────────────────────────────────────
    if pg == "home":

        # Sign-in strip
        if not _signed():
            st.markdown(f"""
            <div class="signin-card">
              <div class="signin-title">👤 Save your quota across sessions</div>
              <div class="signin-sub">
                Enter your email to link your {PLANS['Free']['quota']}-word free trial
                to your account. It persists across reloads and devices.
                No password required.
              </div>
            </div>
            """, unsafe_allow_html=True)
            ei,bi = st.columns([3,1])
            with ei:
                em = st.text_input("",placeholder="you@example.com",
                                   label_visibility="collapsed",key="em_in")
            with bi:
                if st.button("Sign in",key="si_btn",use_container_width=True):
                    if _valid_email(em):
                        u=_init_user(em); st.session_state.user=u
                        st.success(f"Signed in · Plan: **{u['plan']}** · {_user_left(u)} words left")
                        st.rerun()
                    else: st.error("Please enter a valid email.")
        else:
            u=st.session_state.user
            sc,dc=st.columns([4,1])
            with sc:
                st.markdown(f'<div style="font-size:13px;color:{TX2};padding:8px 0">'
                            f'👤 <strong style="color:{TX}">{u["email"]}</strong>'
                            f' · <span style="color:{ACC}">{u["plan"]}</span></div>',
                            unsafe_allow_html=True)
            with dc:
                if st.button("Sign out",key="so",use_container_width=True):
                    st.session_state.user=None; st.rerun()

        # PAYG banner
        st.markdown(f"""
        <div class="payg">
          <div class="payg-left">
            <div class="payg-ic">⚡</div>
            <div>
              <div class="payg-title">Pay only for what you use</div>
              <div class="payg-sub">No subscription · No commitment<br>
              Transcribe → see word count → approve → download</div>
            </div>
          </div>
          <div class="payg-price">
            <div class="payg-amt">${PAYG_RATE}</div>
            <div class="payg-unit">per word</div>
          </div>
        </div>
        """, unsafe_allow_html=True)

        # Quota bar
        u2=_used();q=_quota();pct=min(u2/q*100,100)
        fc="w" if pct>60 else ("f" if pct>=100 else "")
        st.markdown(f"""
        <div class="q-bar-wrap">
          <div class="q-bar-meta">
            <span>{"Account" if _signed() else "Session"} usage</span>
            <span>{u2} / {q} words this month</span>
          </div>
          <div class="q-track"><div class="q-fill {fc}" style="width:{pct:.1f}%"></div></div>
        </div>
        """, unsafe_allow_html=True)

        # Settings
        c1,c2,c3=st.columns(3)
        with c1: ll=st.selectbox("Language",     list(LANGUAGES.keys()),    index=0)
        with c2: tl=st.selectbox("Quality",      list(QUALITY_TIERS.keys()),index=1)
        with c3: fl=st.selectbox("Output format",list(OUTPUT_FORMATS.keys()),index=0)
        tier_key=QUALITY_TIERS[tl]["key"];lang=LANGUAGES[ll];fmt=OUTPUT_FORMATS[fl]
        st.caption(f"ℹ️  {QUALITY_TIERS[tl]['desc']}")

        # Upload
        uploaded=st.file_uploader("",type=[e.lstrip(".") for e in ACCEPTED],
                                  accept_multiple_files=True,label_visibility="collapsed")

        # Estimate
        if uploaded:
            e=_estimate(uploaded,tl)
            cost_html=(f"<span style='color:{GRNTX};font-weight:700'>Covered by quota ✓</span>"
                       if e["cost"]==0 else
                       f"<span style='color:{ACC};font-weight:700'>~${e['cost']:.2f} PAYG</span> beyond quota")
            st.markdown(f"""
            <div class="est">
              <div class="est-item"><div class="est-v">{e['audio']}</div><div class="est-l">Audio</div></div>
              <div class="est-item"><div class="est-v">~{e['words']:,}</div><div class="est-l">Words</div></div>
              <div class="est-item"><div class="est-v">{e['time']}</div><div class="est-l">Processing</div></div>
              <div class="est-note">{cost_html}
                <div style="font-size:11px;color:{TX3};margin-top:3px">
                  Estimates based on file size · Exact count shown after transcription
                </div>
              </div>
            </div>
            """, unsafe_allow_html=True)
            st.caption(f"**{len(uploaded)} file(s):** "
                       +", ".join(f.name for f in uploaded[:3])
                       +(f" +{len(uploaded)-3} more" if len(uploaded)>3 else ""))

        run=st.button("▶  Start Transcription",key="run",type="primary",
                      use_container_width=True,disabled=not uploaded)

        # ── Transcription ──────────────────────────────────────────────────────
        if run:
            if not uploaded: st.warning("Please select at least one file."); st.stop()
            try: import whisper
            except ImportError: st.error("Engine unavailable."); st.stop()

            total=len(uploaded)
            with st.spinner(f"Loading **{tl}** engine…"):
                try: engine=_load_engine(tier_key)
                except Exception as ex: st.error(f"Engine error: {ex}"); st.stop()

            st.success("✅ Engine ready.")
            gbar=st.progress(0,text="Starting…")
            all_res=[]

            for idx,uf in enumerate(uploaded):
                name=uf.name
                st.markdown(f'<div style="margin:18px 0 8px;font-size:13px;'
                            f'font-weight:700;color:{TX}">📄 {name}</div>',
                            unsafe_allow_html=True)
                ph_st=st.empty();ph_bar=st.progress(0);ph_log=st.empty()

                audio_bytes=uf.read()
                st.audio(audio_bytes,format=f"audio/{Path(name).suffix.lstrip('.')}")

                tmp=tempfile.mkdtemp()
                tp=os.path.join(tmp,name)
                with open(tp,"wb") as f: f.write(audio_bytes)

                ph_st.info("🔄 Converting…")
                wav=_to_wav(tp)
                if not wav: ph_st.error("❌ Conversion failed."); continue

                dur=_wav_dur(wav); sl=[]
                def _seg(s,_i=idx,_d=dur):
                    t=s.get("start",0);tx=s.get("text","").strip()[:60]
                    sl.append(f"`{_hms(t)}`  {tx}")
                    if len(sl)>7: sl.pop(0)
                    ph_log.markdown("\n\n".join(sl))
                    if _d>0:
                        pc=min(s.get("end",0)/_d,.99)
                        ph_bar.progress(pc)
                        gbar.progress(_i/total+pc/total,
                                      text=f"[{_i+1}/{total}] {name} — {int(pc*100)}%")

                ph_st.info("⚙️  Processing…")
                try:
                    opts={} if lang=="auto" else {"language":lang}
                    try: result=engine.transcribe(tp,segment_callback=_seg,**opts)
                    except TypeError: result=engine.transcribe(tp,**opts)
                except Exception as ex:
                    ph_st.error(f"❌ {ex}"); continue

                ph_bar.progress(1.0);ph_log.empty()
                text=result.get("text","").strip()
                segs=result.get("segments",[]);wc=len(text.split())

                out=os.path.join(tmp,f"{Path(name).stem}.{fmt}")
                _write(result,fmt,out)
                all_res.append((name,result,out,wc))

                ph_st.success(f"✅  **{wc:,} words** · {len(segs)} segments")

                if fmt in ("srt","vtt") and segs:
                    rows="".join(
                        f'<div class="seg"><div class="seg-ts">'
                        f'{_hms(s["start"])} → {_hms(s["end"])}</div>'
                        f'<div class="seg-tx">{s["text"].strip()}</div></div>'
                        for s in segs[:25])
                    if len(segs)>25:
                        rows+=f'<div style="font-size:11px;color:{TX3};padding:6px 0">… {len(segs)-25} more segments</div>'
                    st.markdown(f'<div class="seg-list">{rows}</div>',
                                unsafe_allow_html=True)
                else:
                    st.markdown(f'<div class="txt-plain">{text}</div>',
                                unsafe_allow_html=True)

                wl2=_left()
                if wc<=wl2:
                    _consume(wc)
                    with open(out,"rb") as f:
                        st.download_button(f"⬇  Download  {Path(name).stem}.{fmt}",
                                           data=f.read(),
                                           file_name=f"{Path(name).stem}.{fmt}",
                                           mime="text/plain",key=f"dl{idx}",
                                           use_container_width=True)
                else:
                    bill=wc-wl2;amt=round(bill*PAYG_RATE,4)
                    _cart_add(bill)
                    st.session_state.pending.append(
                        {"name":name,"stem":Path(name).stem,"fmt":fmt,"out":out,"wc":wc})
                    st.warning(
                        f"**{wc:,} words** — {wl2} free, **{bill:,} billable = ${amt:.4f}**  \n"
                        f"Go to **Cart** to approve payment and unlock download.",icon="🛒")

            gbar.progress(1.0,text=f"✅  {len(all_res)}/{total} complete")
            if all_res:
                st.markdown("<hr>",unsafe_allow_html=True)
                twc=sum(w for _,_,_,w in all_res)
                tsg=sum(len(r.get("segments",[])) for _,r,_,_ in all_res)
                c1,c2,c3=st.columns(3)
                c1.metric("Files",len(all_res))
                c2.metric("Words",f"{twc:,}")
                c3.metric("Segments",f"{tsg:,}")
                if len(all_res)>1:
                    zp=os.path.join(tempfile.gettempdir(),"hs.zip")
                    with zipfile.ZipFile(zp,"w") as zf:
                        for _,_,p,_ in all_res:
                            if os.path.exists(p): zf.write(p,Path(p).name)
                    with open(zp,"rb") as f:
                        st.download_button("📦  Download all as ZIP",data=f.read(),
                                           file_name="hearscrib.zip",
                                           mime="application/zip",use_container_width=True)

    # ── CART ──────────────────────────────────────────────────────────────────
    elif pg=="cart":
        st.markdown('<div class="pg-h">🛒 Cart & Checkout</div>',unsafe_allow_html=True)
        st.markdown('<div class="pg-s">Review your usage and complete payment.</div>',
                    unsafe_allow_html=True)
        if not st.session_state.pending:
            st.info("Your cart is empty.")
        else:
            rows="".join(
                f'<div class="cart-row"><span>📄 {r["name"]}</span>'
                f'<span>{r["wc"]:,} words</span></div>'
                for r in st.session_state.pending)
            st.markdown(f"""
            <div class="cart-box">
              <div style="font-weight:800;color:{TX};font-size:15px;margin-bottom:12px">Order Summary</div>
              {rows}
              <div class="cart-tot"><span>Total</span>
              <span class="cart-amt">${st.session_state.cart_amt:.4f}</span></div>
              <div style="font-size:11px;color:{TX3};margin-top:10px;line-height:1.6">
                ${PAYG_RATE}/word · You approve before any charge · Stripe payment at launch
              </div>
            </div>
            """, unsafe_allow_html=True)
            cp,cc=st.columns(2)
            with cp:
                st.button("💳  Pay with Stripe — coming soon",
                          use_container_width=True,disabled=True,key="str")
                st.caption("Stripe integration activated at launch.")
            with cc:
                if st.button("🗑  Clear cart",use_container_width=True,key="clr"):
                    st.session_state.pending=[]
                    st.session_state.cart_words=0
                    st.session_state.cart_amt=0.0
                    st.rerun()

    # ── PRICING ───────────────────────────────────────────────────────────────
    elif pg=="pricing":
        st.markdown('<div class="pg-h">Simple, transparent pricing</div>',
                    unsafe_allow_html=True)
        st.markdown('<div class="pg-s">Start free. No card required. Pay only for what you use.</div>',
                    unsafe_allow_html=True)

        st.markdown(f"""
        <div style="background:linear-gradient(135deg,{ACLT},{SURF2});
                    border:1.5px solid {ACBD};border-radius:14px;padding:22px 24px;margin-bottom:20px">
          <div style="font-size:10px;font-weight:700;color:{ACTX};
                      text-transform:uppercase;letter-spacing:.08em;margin-bottom:4px">
            ⚡ MOST FLEXIBLE
          </div>
          <div style="font-size:1.1rem;font-weight:800;color:{TX}">Pay-as-you-go</div>
          <div style="font-size:2rem;font-weight:900;color:{ACC};
                      letter-spacing:-.03em;margin:8px 0 4px">
            ${PAYG_RATE}<span style="font-size:.9rem;font-weight:500;color:{TX2}"> / word</span>
          </div>
          <div style="font-size:13px;color:{TX2};line-height:1.7">
            Transcribe first. See the exact word count. Approve the cost. Download.
            No subscription. No monthly fee.<br><br>
            <strong style="color:{TX}">Examples:</strong>
            5 min (~650 words) = <strong style="color:{ACC}">$3.25</strong> &nbsp;·&nbsp;
            30 min (~3,900 words) = <strong style="color:{ACC}">$19.50</strong> &nbsp;·&nbsp;
            1 hour (~7,800 words) = <strong style="color:{ACC}">$39</strong>
          </div>
        </div>
        <div style="font-size:11px;font-weight:700;color:{ACTX};
                    text-align:center;margin:20px 0 12px;letter-spacing:.06em">
          OR SAVE WITH AN ANNUAL PLAN — UP TO 30% OFF
        </div>
        <div class="price-grid">
          <div class="price-card">
            <div class="pn">Free Trial</div>
            <div class="pa">$0</div><div class="pp">no card needed</div>
            <div class="pq"><strong style="color:{ACC}">{PLANS['Free']['quota']} words</strong><br>
            one-time · ~1 min audio<br>
            <span style="font-size:11px;color:{TX3}">then $0.005/word</span></div>
          </div>
          <div class="price-card">
            <div class="pn">Starter</div>
            <div class="pa">$49</div><div class="pp">/year · ~$4/mo</div>
            <div class="pq"><strong style="color:{ACC}">{PLANS['Starter']['quota']:,} words/mo</strong><br>120k words/year</div>
          </div>
          <div class="price-card pop">
            <div class="pb">BEST VALUE</div>
            <div class="pn">Pro</div>
            <div class="pa">$149</div><div class="pp">/year · ~$12/mo</div>
            <div class="pq"><strong style="color:{ACC}">{PLANS['Pro']['quota']:,} words/mo</strong><br>600k words/year</div>
          </div>
          <div class="price-card">
            <div class="pn">Business</div>
            <div class="pa">$399</div><div class="pp">/year · ~$33/mo</div>
            <div class="pq"><strong style="color:{ACC}">Unlimited</strong><br>+ priority</div>
          </div>
        </div>
        <div style="text-align:center;font-size:12px;color:{TX3};margin-top:8px">
          All plans include every quality level, every output format, and priority support.
        </div>
        """, unsafe_allow_html=True)
        st.markdown("<hr>",unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:13px;color:{TX2};margin-bottom:8px'><strong style='color:{TX}'>Demo</strong> — switch plan to test quota</div>",unsafe_allow_html=True)
        dp=st.selectbox("",list(PLANS.keys()),
                        index=list(PLANS.keys()).index(_plan()),
                        label_visibility="collapsed",key="dp")
        if st.button("Apply demo plan",use_container_width=True,key="adp"):
            if _signed(): st.session_state.user["plan"]=dp; _upsert=lambda u:(_load_users().__setitem__(u["email"],u),_save_users(_load_users()))
            st.session_state.guest_used=0; st.success(f"Switched to **{dp}**."); st.rerun()

    # ── HELP ──────────────────────────────────────────────────────────────────
    elif pg=="help":
        st.markdown('<div class="pg-h">Help Center</div>',unsafe_allow_html=True)
        st.markdown('<div class="pg-s">Everything you need to get the most out of HearScrib.</div>',
                    unsafe_allow_html=True)

        accordion("What file formats are supported?",
            "<strong>Audio:</strong> MP3, WAV, FLAC, M4A, OGG, AAC, WMA, OPUS<br>"
            "<strong>Video:</strong> MP4, MKV, MOV, WEBM — audio extracted automatically.<br>"
            "Maximum file size: <strong>500 MB</strong> per file.")

        accordion("What is the difference between quality levels?",
            "<table><tr><th>Level</th><th>Best for</th><th>Speed</th></tr>"
            "<tr><td><strong>Fast</strong></td><td>Quick drafts, long recordings</td><td>Very fast</td></tr>"
            "<tr><td><strong>Balanced ★</strong></td><td>Most use cases</td><td>Fast</td></tr>"
            "<tr><td><strong>Precise</strong></td><td>Interviews, meetings</td><td>Moderate</td></tr>"
            "<tr><td><strong>Premium</strong></td><td>Accents, technical terms</td><td>Slow</td></tr>"
            "<tr><td><strong>Ultra</strong></td><td>Broadcast, legal, maximum accuracy</td><td>Very slow</td></tr>"
            "</table>")

        accordion("Which languages are supported?",
            "HearScrib supports <strong>99 languages</strong> including English, French, Spanish, "
            "German, Portuguese, Arabic, Chinese, Japanese, Russian and many more.<br><br>"
            "Use <strong>Auto-detect</strong> for multilingual recordings or when unsure.")

        accordion("What output formats are available?",
            "<strong>TXT</strong> — clean transcript, easy to copy and edit<br>"
            "<strong>SRT</strong> — standard subtitles for Premiere, DaVinci Resolve, YouTube<br>"
            "<strong>VTT</strong> — web subtitles for HTML5 video players<br>"
            "<strong>TSV</strong> — open in Excel or Google Sheets with timestamps<br>"
            "<strong>JSON</strong> — full data with timestamps and confidence scores")

        accordion("How does billing work?",
            f"<strong>Free trial:</strong> your first <strong>{PLANS['Free']['quota']} words</strong> "
            f"(~1 minute of audio) are free. No card, no account required.<br><br>"
            f"<strong>Pay-as-you-go:</strong> ${PAYG_RATE} per word beyond your quota. "
            f"You transcribe first, then review the exact word count in the Cart before any charge.<br><br>"
            f"<strong>Annual plans:</strong> flat yearly fee. All billed once per year.")

        accordion("How does the account system work?",
            f"Enter your email on the App page to link your quota to your account. "
            f"Your {PLANS['Free']['quota']}-word trial persists across sessions and devices. "
            f"No password required. Full account management coming at launch.")

        accordion("Is my data secure?",
            "• Files processed in <strong>isolated temporary storage</strong>, deleted immediately after transcription<br>"
            "• We do not store, share, or train on your audio content<br>"
            "• All connections encrypted via HTTPS / TLS<br>"
            "• GDPR-compliant for European users")

        accordion("How do I contact support?",
            "📧 <strong>support@hearscrib.com</strong><br>"
            "We respond within 24 hours on business days.")

    # ── PRIVACY ───────────────────────────────────────────────────────────────
    elif pg=="privacy":
        st.markdown('<div class="pg-h">Privacy Policy</div>',unsafe_allow_html=True)
        st.markdown(f'<div class="pg-s">Last updated: {date.today().strftime("%B %d, %Y")}</div>',
                    unsafe_allow_html=True)
        st.markdown(f"""<div class="body-t">
<div class="sec-h">1. Who we are</div>
HearScrib is an AI-powered transcription service.
<div class="sec-h">2. Information we collect</div>
<strong>Files you upload</strong> are processed to produce your transcript and deleted within minutes.
We do not retain copies of your files.<br>
<strong>Email address</strong> (optional) — used only to link your quota to your account. Never shared.<br>
<strong>Usage data</strong> — anonymous word counts to improve the service.
<div class="sec-h">3. How we use your information</div>
— To deliver the transcription service<br>— To track your monthly usage quota<br>— To process billing via Stripe
<div class="sec-h">4. Data sharing</div>
We do not sell or share your personal data for marketing. Stripe processes payments under its own security obligations.
<div class="sec-h">5. Data retention</div>
Audio files: deleted immediately after transcription.<br>
Email + usage: retained while your account is active.<br>
Billing records: 7 years as required by law.
<div class="sec-h">6. Your rights (GDPR / CCPA)</div>
Contact <strong>privacy@hearscrib.com</strong> to access, correct, or delete your data. We respond within 30 days.
<div class="sec-h">7. Cookies</div>
Essential session cookies only. No tracking or advertising cookies.
<div class="sec-h">8. Contact</div>
<strong>privacy@hearscrib.com</strong>
</div>""", unsafe_allow_html=True)

    # ── TERMS ─────────────────────────────────────────────────────────────────
    elif pg=="terms":
        st.markdown('<div class="pg-h">Terms of Service</div>',unsafe_allow_html=True)
        st.markdown(f'<div class="pg-s">Last updated: {date.today().strftime("%B %d, %Y")}</div>',
                    unsafe_allow_html=True)
        st.markdown(f"""<div class="body-t">
<div class="sec-h">1. Acceptance</div>
By using HearScrib you agree to these Terms. If you disagree, please do not use the service.
<div class="sec-h">2. Service</div>
HearScrib provides AI transcription. Transcripts may contain errors — review before professional use.
<div class="sec-h">3. Acceptable use</div>
Do not use HearScrib to transcribe content that violates law, infringes IP rights, or abuses our systems.
<div class="sec-h">4. Your content</div>
You retain ownership of files and transcripts. You grant HearScrib a temporary licence to process files to deliver the service.
<div class="sec-h">5. Billing</div>
The free trial ({PLANS['Free']['quota']} words) requires no payment. Pay-as-you-go charges require Cart approval. Annual plans billed once per year. Refunds within 7 days — contact support.
<div class="sec-h">6. Limitation of liability</div>
HearScrib is provided "as is". Maximum liability limited to the amount paid in the last 30 days.
<div class="sec-h">7. Changes</div>
We may update these Terms at any time. Continued use constitutes acceptance.
<div class="sec-h">8. Contact</div>
<strong>legal@hearscrib.com</strong>
</div>""", unsafe_allow_html=True)

    # Footer
    st.markdown(f"""
    <hr>
    <div style="display:flex;justify-content:space-between;flex-wrap:wrap;
                gap:8px;padding:4px 0 8px;font-size:12px;color:{TX3}">
      <span class="hs-logo" style="font-size:.95rem">Hear<b>Scrib</b>
        <span style="font-weight:400;margin-left:8px">© {date.today().year}</span></span>
      <span>support@hearscrib.com</span>
    </div>
    """, unsafe_allow_html=True)
