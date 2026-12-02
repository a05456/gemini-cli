"""Browser UI for Gemini CLI. Cookies are kept on the server, not in browser storage."""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
import uvicorn

from .client import GeminiSession

app = FastAPI(title="Gemini Web", docs_url=None, redoc_url=None)
_session: GeminiSession | None = None
_session_lock = asyncio.Lock()
_cookie_file = Path.home() / ".gemini-cli" / "web-cookies.txt"
_proxy: str | None = None

PAGE = r"""<!doctype html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Gemini Web</title>
<style>
:root{color-scheme:dark;font-family:system-ui,Arial;background:#10131b;color:#eef2ff}
*{box-sizing:border-box}body{margin:0;padding:24px;max-width:900px;margin-inline:auto}
.card{background:#1b2230;border:1px solid #303b50;border-radius:16px;padding:22px;margin:16px 0}
h1{margin:0 0 8px;font-size:27px}.muted{color:#aab6ca;font-size:14px}
label{display:block;margin:14px 0 6px;font-weight:600}
input,textarea{width:100%;padding:12px;border-radius:9px;border:1px solid #43516a;background:#111722;color:#fff;font:inherit}
textarea{min-height:100px;resize:vertical}button{border:0;border-radius:9px;padding:12px 18px;background:#647cf5;color:white;font:inherit;font-weight:700;cursor:pointer;margin-top:12px}
button:disabled{opacity:.5;cursor:wait}.secondary{background:#344258}.row{display:flex;gap:10px;flex-wrap:wrap}
#status{white-space:pre-wrap;margin-top:12px;color:#a9e6c0}.error{color:#ffaaa8!important}
#answer{white-space:pre-wrap;line-height:1.7;min-height:80px}.hidden{display:none}
</style></head><body>
<h1>Gemini Web</h1><div class="muted">ממשק Gemini דרך שרת Azure · פורט 8001</div>
<section class="card">
<h2>אבטחת גישה</h2>
<label>מפתח גישה שמופיע בטרמינל לאחר הפעלת start.sh</label>
<input id="access" type="password" autocomplete="off" placeholder="Access key">
<p class="muted">המפתח נשמר בזיכרון הדף בלבד. אין לשתף את כתובת השרת או את המפתח.</p>
</section>
<section class="card">
<h2>חיבור לחשבון</h2>
<label>__Secure-1PSID</label><input id="psid" type="password" autocomplete="off" placeholder="הדבק כאן את ערך העוגייה">
<label>__Secure-1PSIDTS (אופציונלי)</label><input id="psidts" type="password" autocomplete="off" placeholder="הדבק כאן אם קיים">
<label>כתובת Proxy (אופציונלי)</label><input id="proxy" type="text" placeholder="http://host:port">
<button id="connect" onclick="connectGemini()">התחבר ל-Gemini</button>
<div id="status">ממתין לחיבור.</div>
</section>
<section class="card">
<h2>שיחה</h2>
<label>ההודעה שלך</label><textarea id="prompt" placeholder="כתוב הודעה ל-Gemini..."></textarea>
<button id="send" onclick="sendMessage()">שלח</button>
<div id="answer"></div>
</section>
<script>
const $=id=>document.getElementById(id);
async function api(path,data){
 const base=new URL(window.location.href);
 if(!base.pathname.endsWith('/'))base.pathname+='/';
 const target=new URL(path.replace(/^\/+/, ''),base);
 const r=await fetch(target.toString(),{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-Access-Key':$('access').value},body:JSON.stringify(data||{})});
 const raw=await r.text();let obj;
 try{obj=JSON.parse(raw)}catch(e){throw new Error('השרת החזיר תשובה שאינה JSON (HTTP '+r.status+'): '+raw.slice(0,350))}
 if(!r.ok||obj.ok===false)throw new Error(obj.error||obj.detail||('HTTP '+r.status));
 return obj;
}
function showStatus(s,bad=false){$('status').textContent=s;$('status').className=bad?'error':''}
async function connectGemini(){
 $('connect').disabled=true;showStatus('מתחבר...');
 try{
  const x=await api('api/connect',{psid:$('psid').value,psidts:$('psidts').value,proxy:$('proxy').value});
  showStatus(x.message||'מחובר בהצלחה');
 }catch(e){showStatus(e.message,true)}finally{$('connect').disabled=false}
}
async function sendMessage(){
 const prompt=$('prompt').value.trim();if(!prompt)return;
 $('send').disabled=true;$('answer').textContent='Gemini חושב...';
 try{const x=await api('api/chat',{prompt});$('answer').textContent=x.reply||'(תשובה ריקה)';}
 catch(e){$('answer').textContent='שגיאה: '+e.message}
 finally{$('send').disabled=false}
}
$('prompt').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendMessage()}});
</script></body></html>"""

class ConnectRequest(BaseModel):
    psid: str = Field(min_length=10, max_length=10000)
    psidts: str = Field(default="", max_length=10000)
    proxy: str = Field(default="", max_length=2000)

class ChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=50000)

def _check_key(key: str | None) -> None:
    expected = os.environ.get("GEMINI_WEB_ACCESS_KEY", "")
    if not expected or not key or not hmac.compare_digest(key, expected):
        raise HTTPException(status_code=401, detail="מפתח גישה שגוי או חסר")

@app.get("/", response_class=HTMLResponse)
async def home():
    return HTMLResponse(PAGE, headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})

@app.get("/health")
async def health():
    return {"ok": True, "service": "gemini-web"}

@app.post("/api/connect")
async def connect(req: ConnectRequest, x_access_key: str | None = Header(default=None)):
    global _session, _proxy
    _check_key(x_access_key)
    async with _session_lock:
        new_file = None
        new_session = None
        try:
            _cookie_file.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                "# Netscape HTTP Cookie File",
                f".google.com\tTRUE\t/\tTRUE\t0\t__Secure-1PSID\t{req.psid.strip()}",
            ]
            if req.psidts.strip():
                lines.append(f".google.com\tTRUE\t/\tTRUE\t0\t__Secure-1PSIDTS\t{req.psidts.strip()}")
            fd, name = tempfile.mkstemp(prefix="gemini-web-", suffix=".txt", dir=str(_cookie_file.parent))
            os.chmod(name, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            new_file = Path(name)
            new_session = GeminiSession(new_file, proxy=req.proxy.strip() or None)
            await new_session.init()
            old = _session
            _session = new_session
            _proxy = req.proxy.strip() or None
            if old:
                await old.close()
            if _cookie_file.exists():
                _cookie_file.unlink()
            new_file.replace(_cookie_file)
            return {"ok": True, "message": "החיבור ל-Gemini הצליח. אפשר לשלוח הודעה."}
        except Exception as exc:
            if new_session:
                await new_session.close()
            if new_file and new_file.exists():
                new_file.unlink()
            message = str(exc)
            if "<" in message and ("<Error" in message or "<html" in message.lower()):
                message = "השרת החזיר XML/HTML במקום תשובת Gemini. בדוק Proxy וכתובת יעד. פרטים: " + message[:500]
            raise HTTPException(status_code=502, detail=message[:1200]) from exc

@app.post("/api/chat")
async def chat(req: ChatRequest, x_access_key: str | None = Header(default=None)):
    _check_key(x_access_key)
    if not _session:
        raise HTTPException(status_code=409, detail="יש להתחבר תחילה באמצעות העוגיות")
    try:
        chunks: list[str] = []
        async for chunk in _session.send_stream(req.prompt):
            delta = getattr(chunk, "text_delta", "") or ""
            if delta:
                chunks.append(delta)
        return JSONResponse({"ok": True, "reply": "".join(chunks)})
    except Exception as exc:
        message = str(exc)
        if "<" in message:
            message = "התקבלה תשובת XML/HTML במקום JSON. בדוק את Proxy ואת תשובת השרת. " + message[:500]
        raise HTTPException(status_code=502, detail=message[:1200]) from exc

@app.on_event("shutdown")
async def shutdown():
    if _session:
        await _session.close()

def run():
    host = os.environ.get("GEMINI_WEB_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", os.environ.get("GEMINI_WEB_PORT", "8001")))
    if not os.environ.get("GEMINI_WEB_ACCESS_KEY"):
        raise SystemExit("GEMINI_WEB_ACCESS_KEY חסר. הפעל באמצעות ./start.sh")
    uvicorn.run("gemini_cli.web:app", host=host, port=port, proxy_headers=True)


if __name__ == "__main__":
    run()
