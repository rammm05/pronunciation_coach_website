"""
Pronunciation Coach v2 backend (FastAPI + Groq).

Endpoints
  GET  /api/health      -> {ok, ai, whisper, chat}
  POST /api/transcribe  multipart(audio, lang)                 -> {text}
  POST /api/coach       JSON {mode, text, history?, ...}       -> depends on mode

Coach modes
  analyze    -> {grammar, level, tips[], corrections[{wrong, right, why}], rewrite}
  talk       -> {reply, tip}                (optional scenario: casual|hr|shop|phone|gd)
  interview  -> {score, feedback, improved, tip}   (needs question)
  drillgen   -> {sentences[]}               (needs focus, e.g. "v / w")

The Groq key stays on the server. If no key is set the server still starts
and the frontend falls back to its offline mode (ai: false in /api/health).
"""
import json
import os
import time
from collections import defaultdict, deque
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")

API_KEY = os.getenv("GROQ_API_KEY", "").strip()
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "whisper-large-v3-turbo")
CHAT_MODEL = os.getenv("CHAT_MODEL", "llama-3.3-70b-versatile")
RATE_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "30"))
MAX_AUDIO_BYTES = 8 * 1024 * 1024
AI_ON = bool(API_KEY) and not API_KEY.startswith("your_")

client = None
if AI_ON:
    from groq import Groq
    client = Groq(api_key=API_KEY)
else:
    print("[pronunciation-coach] GROQ_API_KEY missing -> running in offline mode (no AI).")

app = FastAPI(title="Pronunciation Coach", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ------------------------------------------------------------ rate limiting
_hits: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path != "/api/health":
        ip = request.client.host if request.client else "?"
        now = time.time()
        q = _hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_PER_MIN:
            return JSONResponse({"detail": "Too many requests, slow down a little."}, status_code=429)
        q.append(now)
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Permissions-Policy", "microphone=(self)")
    return resp


def need_ai():
    if not AI_ON:
        raise HTTPException(status_code=503, detail="AI backend not configured")


# ---------------------------------------------------------------- transcribe
@app.post("/api/transcribe")
async def transcribe(audio: UploadFile = File(...), lang: str = Form("en-IN")):
    need_ai()
    data = await audio.read()
    if len(data) < 800:
        return {"text": ""}
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Recording too large")
    try:
        r = client.audio.transcriptions.create(
            file=(audio.filename or "speech.webm", data, audio.content_type or "audio/webm"),
            model=WHISPER_MODEL,
            language=(lang or "en").split("-")[0],
            temperature=0,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Groq transcription failed: {e}")
    return {"text": (r.text or "").strip()}


# --------------------------------------------------------------------- coach
class CoachIn(BaseModel):
    mode: str
    text: str = Field(default="", max_length=6000)
    history: list[dict] | None = None
    scenario: str | None = None
    question: str | None = None
    focus: str | None = None


ANALYZE_SYSTEM = (
    "You are an English speaking coach for an Indian learner. The text is a speech transcript, "
    "so ignore punctuation and capitalisation. Reply ONLY with JSON: "
    '{"grammar": <int 0-100>, "level": "<CEFR A1|A2|B1|B2|C1|C2>", '
    '"tips": ["<short tip>"], '
    '"corrections": [{"wrong": "<exact phrase said>", "right": "<fixed phrase>", "why": "<5-10 words>"}], '
    '"rewrite": "<the whole text rewritten naturally, same meaning>"}. '
    "At most 3 tips and 4 corrections. Use an empty corrections list if there are no mistakes. Be encouraging."
)

SCENARIOS = {
    "casual": "You are a friendly English conversation partner.",
    "hr": "You are an HR interviewer at an Indian IT company running a campus placement interview. Ask one question at a time.",
    "shop": "You are a shopkeeper; the learner is a customer. Stay in role and keep it everyday and simple.",
    "phone": "You are a call-centre colleague on a phone call; the learner practises polite professional phone English.",
    "gd": "You are a group-discussion moderator giving the learner a topic and reacting to their points.",
}

TALK_SYSTEM = (
    "{role} The learner is an Indian English learner. "
    "Reply naturally in 1-3 short sentences and end with a simple follow-up question or prompt. "
    "If the learner made a grammar or word-choice mistake, give ONE short correction as the tip "
    "(e.g. 'Say \"I went\" instead of \"I goed\"'); otherwise give a short encouraging tip. "
    'Reply ONLY with JSON: {{"reply": "<your reply>", "tip": "<one short tip>"}}.'
)

INTERVIEW_SYSTEM = (
    "You are a placement-interview coach. Judge the learner's spoken answer (a transcript) to the "
    "given question for content, structure (STAR: Situation, Task, Action, Result) and clarity. "
    'Reply ONLY with JSON: {"score": <int 0-100>, "feedback": "<2 short sentences>", '
    '"improved": "<a better 60-90 word version of their answer, first person, using their own facts>", '
    '"tip": "<one short tip>"}. Never invent achievements they did not mention; if facts are missing, '
    "use placeholders like [your project]."
)

DRILL_SYSTEM = (
    "You write English pronunciation practice sentences for an Indian learner. "
    "Given a sound focus, write exactly 4 natural sentences, 7-12 words each, that contain many words "
    "with that sound and are easy to read aloud. "
    'Reply ONLY with JSON: {"sentences": ["...", "...", "...", "..."]}.'
)


def history_to_messages(history, current_text):
    msgs = []
    for m in (history or [])[-8:]:
        content = str(m.get("t", "")).strip()[:600]
        if content:
            msgs.append({"role": "user" if m.get("r") == "u" else "assistant", "content": content})
    if msgs and msgs[-1]["role"] == "user" and msgs[-1]["content"] == current_text:
        msgs.pop()
    return msgs


def ask_json(messages, temperature=0.5, max_tokens=500):
    need_ai()
    try:
        r = client.chat.completions.create(
            model=CHAT_MODEL, messages=messages, response_format={"type": "json_object"},
            temperature=temperature, max_tokens=max_tokens,
        )
        return json.loads(r.choices[0].message.content)
    except json.JSONDecodeError:
        raise HTTPException(status_code=502, detail="Model returned invalid JSON")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Groq chat failed: {e}")


def to_int(v, lo=0, hi=100, default=0):
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except (TypeError, ValueError):
        return default


@app.post("/api/coach")
async def coach(p: CoachIn):
    text = p.text.strip()
    mode = p.mode

    if mode == "drillgen":
        focus = (p.focus or "").strip()[:60]
        if not focus:
            raise HTTPException(status_code=400, detail="focus required")
        out = ask_json([{"role": "system", "content": DRILL_SYSTEM},
                        {"role": "user", "content": f"Sound focus: {focus}"}], temperature=0.9, max_tokens=300)
        sents = [str(s).strip() for s in (out.get("sentences") or []) if str(s).strip()][:4]
        if not sents:
            raise HTTPException(status_code=502, detail="No sentences generated")
        return {"sentences": sents}

    if not text:
        raise HTTPException(status_code=400, detail="Empty text")

    if mode == "analyze":
        out = ask_json([{"role": "system", "content": ANALYZE_SYSTEM}, {"role": "user", "content": text}], 0.3, 700)
        level = str(out.get("level", "")).upper().strip()
        if level not in {"A1", "A2", "B1", "B2", "C1", "C2"}:
            level = ""
        corr = []
        for c in (out.get("corrections") or [])[:4]:
            if isinstance(c, dict) and c.get("wrong") and c.get("right"):
                corr.append({k: str(c.get(k, ""))[:160] for k in ("wrong", "right", "why")})
        return {
            "grammar": to_int(out.get("grammar")),
            "level": level,
            "tips": [str(t)[:200] for t in (out.get("tips") or [])][:3],
            "corrections": corr,
            "rewrite": str(out.get("rewrite", ""))[:1200],
        }

    if mode == "interview":
        q = (p.question or "Tell me about yourself.")[:300]
        out = ask_json([{"role": "system", "content": INTERVIEW_SYSTEM},
                        {"role": "user", "content": f"Question: {q}\nAnswer: {text}"}], 0.4, 700)
        return {"score": to_int(out.get("score")), "feedback": str(out.get("feedback", ""))[:500],
                "improved": str(out.get("improved", ""))[:900], "tip": str(out.get("tip", ""))[:250]}

    if mode == "talk":
        role = SCENARIOS.get(p.scenario or "casual", SCENARIOS["casual"])
        msgs = [{"role": "system", "content": TALK_SYSTEM.format(role=role)}]
        msgs += history_to_messages(p.history, text)
        msgs.append({"role": "user", "content": text[:2000]})
        out = ask_json(msgs, 0.6, 400)
        return {"reply": str(out.get("reply", "")).strip(), "tip": str(out.get("tip", "")).strip()}

    raise HTTPException(status_code=400, detail="unknown mode")


@app.get("/api/health")
async def health():
    return {"ok": True, "ai": AI_ON, "whisper": WHISPER_MODEL, "chat": CHAT_MODEL}


# ------------------------------------------------------------------ frontend
STATIC = BASE / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/sw.js")
async def sw():  # served from root so the service worker can control the whole site
    return FileResponse(STATIC / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
async def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")
