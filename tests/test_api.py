import json, os, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["GROQ_API_KEY"] = "test-key"
os.environ["RATE_LIMIT_PER_MIN"] = "1000"
from fastapi.testclient import TestClient
import main

def fake_chat(payload):
    def create(**kw):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

c = TestClient(main.app)

def test_health_and_static():
    assert c.get("/api/health").json()["ai"] is True
    assert c.get("/").status_code == 200
    assert c.get("/sw.js").status_code == 200
    assert c.get("/manifest.webmanifest").status_code == 200

def test_analyze_sanitises():
    main.client = fake_chat({"grammar": 140, "level": "b1", "tips": ["a"] * 9,
        "corrections": [{"wrong": "I goed", "right": "I went", "why": "irregular"}, {"bad": 1}], "rewrite": "I went."})
    r = c.post("/api/coach", json={"mode": "analyze", "text": "I goed home"}).json()
    assert r["grammar"] == 100 and r["level"] == "B1" and len(r["tips"]) == 3
    assert r["corrections"] == [{"wrong": "I goed", "right": "I went", "why": "irregular"}]

def test_interview_talk_drillgen():
    main.client = fake_chat({"score": 72, "feedback": "Good.", "improved": "Better.", "tip": "t"})
    r = c.post("/api/coach", json={"mode": "interview", "text": "my answer here", "question": "Q?"}).json()
    assert r["score"] == 72 and r["improved"] == "Better."
    main.client = fake_chat({"reply": "Hi!", "tip": "ok"})
    r = c.post("/api/coach", json={"mode": "talk", "text": "hello", "scenario": "hr", "history": [{"r": "u", "t": "hello"}]}).json()
    assert r == {"reply": "Hi!", "tip": "ok"}
    main.client = fake_chat({"sentences": ["a b c", "d e f"]})
    assert c.post("/api/coach", json={"mode": "drillgen", "focus": "th"}).json()["sentences"] == ["a b c", "d e f"]

def test_validation():
    assert c.post("/api/coach", json={"mode": "analyze", "text": " "}).status_code == 400
    assert c.post("/api/coach", json={"mode": "nope", "text": "x"}).status_code == 400
    assert c.post("/api/coach", json={"mode": "drillgen", "text": ""}).status_code == 400

def test_offline_mode():
    main.AI_ON = False
    assert c.get("/api/health").json()["ai"] is False
    assert c.post("/api/coach", json={"mode": "talk", "text": "hi"}).status_code == 503
    main.AI_ON = True
