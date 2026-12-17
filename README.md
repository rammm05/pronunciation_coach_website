# Pronunciation Coach v2 (FastAPI + Groq)

Frontend: `static/index.html` · Backend: `main.py` · Only needs a **Groq API key** (optional: the app also works fully offline).

## What's new in v2

| Area | Upgrade |
|---|---|
| AI Analyze | Grammar score + **"wrong → right" corrections**, natural rewrite, estimated **CEFR level** |
| AI Interview | Blends STAR check with AI score, gives feedback and a **stronger version of your answer** |
| AI Drills | **Generate new sentences** for any sound, or type **your own sentence** |
| Role-play | Free Talk scenarios: casual, HR interview, shopping, phone call, group discussion |
| Review mode | **Smart weak-word review**: missed words are collected, mastered words leave the list |
| Hear yourself | Play back your own recording after feedback; **live mic level meter** |
| PWA | Installable on phone, works offline (service worker + manifest) |
| Backend | Server starts **without a key** (offline mode, `/api/health` reports `ai`), rate limiting, upload size limit, security headers, input sanitising, tests |
| UI | AI on/offline badge, 6th tab, more drills, new badge, 3 new FAQ entries |

## Run

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # Mac/Linux: cp .env.example .env  -> paste GROQ_API_KEY
uvicorn main:app --reload
```

Open **http://localhost:8000** in Chrome (mic needs localhost or https).
Check **http://localhost:8000/api/health** -> `{"ok": true, "ai": true, ...}`.

## API

| Endpoint | Purpose |
|---|---|
| `POST /api/transcribe` | audio -> text (Groq Whisper) |
| `POST /api/coach` `mode=analyze` | `{grammar, level, tips, corrections, rewrite}` |
| `POST /api/coach` `mode=interview` (+`question`) | `{score, feedback, improved, tip}` |
| `POST /api/coach` `mode=talk` (+`scenario`) | `{reply, tip}` |
| `POST /api/coach` `mode=drillgen` (+`focus`) | `{sentences}` |

Voice playback uses the browser's built-in speech synthesis. If the backend is down, the frontend falls back to offline mode automatically.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q tests
```

## Deploy (Render / Railway)

- Build: `pip install -r requirements.txt`
- Start: `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Env vars: `GROQ_API_KEY` (never commit `.env`); optional `RATE_LIMIT_PER_MIN`.
- Serve over **https** so the microphone and the service worker work.

## Ideas for v3
Hindi tips, accounts + cloud sync, phoneme-level scoring, spaced-repetition scheduling.
