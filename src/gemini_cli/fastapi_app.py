"""FastAPI web interface for Gemini - works through proxies (no WebSocket needed)."""

import asyncio
import json
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from gemini_webapi import GeminiClient


class CookieRequest(BaseModel):
    psid: str
    psidts: str = ""

from .cookies import parse_cookies

app = FastAPI(title="Gemini Web")

# Session storage (in-memory for demo)
sessions = {}
chat_histories = {}

# HTML template
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Gemini Web</title>
    <style>
        * { box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 0; padding: 20px; background: #f5f5f5; }
        .container { max-width: 1200px; margin: 0 auto; display: grid; grid-template-columns: 300px 1fr; gap: 20px; }
        .sidebar { background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
        .main { background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
        h1, h2, h3 { margin-top: 0; }
        .form-group { margin-bottom: 15px; }
        label { display: block; margin-bottom: 5px; font-weight: 500; }
        input, textarea, select { width: 100%; padding: 8px; border: 1px solid #ddd; border-radius: 4px; }
        button { background: #1e88e5; color: white; border: none; padding: 10px 20px; border-radius: 4px; cursor: pointer; }
        button:hover { background: #1565c0; }
        button:disabled { background: #ccc; cursor: not-allowed; }
        .chat-messages { max-height: 500px; overflow-y: auto; margin-bottom: 20px; }
        .message { padding: 10px; margin-bottom: 10px; border-radius: 4px; }
        .message.user { background: #e3f2fd; }
        .message.assistant { background: #f5f5f5; }
        .status { padding: 10px; margin-bottom: 10px; border-radius: 4px; }
        .status.connected { background: #c8e6c9; color: #2e7d32; }
        .status.disconnected { background: #ffcdd2; color: #c62828; }
        .file-item { background: #f5f5f5; padding: 5px 10px; margin: 5px 0; border-radius: 4px; display: flex; justify-content: space-between; align-items: center; }
        .hidden { display: none; }
        @media (max-width: 768px) { .container { grid-template-columns: 1fr; } }
    </style>
</head>
<body>
    <div class="container">
        <div class="sidebar">
            <h2>🎛️ Settings</h2>
            <div id="connection-status" class="status disconnected">⚠️ Not connected</div>

            <h3>🍪 Cookies</h3>
            <p style="font-size: 12px; color: #666;"><strong>Option 1:</strong> Log in to <a href="https://gemini.google.com" target="_blank">gemini.google.com</a>, open DevTools (F12), go to Application → Cookies → gemini.google.com, copy __Secure-1PSID value and paste below:</p>
            <div class="form-group">
                <label>__Secure-1PSID:</label>
                <input type="password" id="psid" placeholder="Paste from DevTools">
            </div>
            <div class="form-group">
                <label>__Secure-1PSIDTS (optional):</label>
                <input type="password" id="psidts" placeholder="Optional">
            </div>
            <button onclick="connectManual()">Connect</button>
            <div id="cookie-status" style="margin-top: 10px; font-size: 12px;"></div>

            <p style="font-size: 12px; color: #666; margin-top: 20px;"><strong>Option 2:</strong> Or use the cookies file you already have:</p>
            <div class="form-group">
                <label>Or paste full cookies file content:</label>
                <textarea id="cookies-file-content" rows="5" placeholder="Paste the entire content of gemini.google.com_cookies.txt"></textarea>
            </div>
            <button onclick="parseAndConnect()">Parse & Connect</button>

            <h3>📎 Attach Files</h3>
            <input type="file" id="attachment-file" multiple>
            <button onclick="attachFile()">Attach</button>
            <div id="attached-files"></div>

            <h3>💾 Chat</h3>
            <div class="form-group">
                <label>Save as:</label>
                <input type="text" id="chat-name" placeholder="my-chat">
            </div>
            <button onclick="saveChat()">Save Chat</button>
            <button onclick="newChat()">New Chat</button>
        </div>

        <div class="main">
            <h1>💬 Gemini Web Chat</h1>
            <div id="chat-messages" class="chat-messages"></div>
            <div class="form-group">
                <textarea id="message-input" rows="3" placeholder="Type your message..."></textarea>
            </div>
            <button onclick="sendMessage()" id="send-btn" disabled>Send</button>
        </div>
    </div>

    <script>
        let sessionId = null;

        function getCookie(name) {
            const value = `; ${document.cookie}`;
            const parts = value.split(`; ${name}=`);
            if (parts.length === 2) return parts.pop().split(';').shift();
            return null;
        }

        async function extractCookies() {
            const status = document.getElementById('cookie-status');
            status.textContent = 'Checking for Gemini cookies...';

            // Try to get cookies from document.cookie
            const psid = getCookie('__Secure-1PSID');
            const psidts = getCookie('__Secure-1PSIDTS');

            if (psid) {
                status.textContent = '✅ Found cookies! Connecting...';
                await connectWithCookies(psid, psidts || '');
            } else {
                status.textContent = '❌ No Gemini cookies found. Please log in to gemini.google.com first, or use manual input below.';
                document.getElementById('manual-input').classList.remove('hidden');
            }
        }

        async function connectWithCookies(psid, psidts) {
            try {
                const url = `/api/connect-manual?psid=${encodeURIComponent(psid)}&psidts=${encodeURIComponent(psidts)}`;
                const response = await fetch(url);
                const data = await response.json();

                if (data.session_id) {
                    sessionId = data.session_id;
                    document.getElementById('connection-status').className = 'status connected';
                    document.getElementById('connection-status').textContent = '✅ Connected';
                    document.getElementById('send-btn').disabled = false;
                    document.getElementById('cookie-status').textContent = '✅ Connected successfully!';
                    loadChat();
                } else {
                    document.getElementById('cookie-status').textContent = '❌ Failed: ' + (data.error || 'Unknown error');
                    document.getElementById('manual-input').classList.remove('hidden');
                }
            } catch (e) {
                document.getElementById('cookie-status').textContent = '❌ Error: ' + e.message;
                document.getElementById('manual-input').classList.remove('hidden');
            }
        }

        async function connectManual() {
            const psid = document.getElementById('psid').value.trim();
            const psidts = document.getElementById('psidts').value.trim();

            if (!psid) {
                alert('Please paste __Secure-1PSID');
                return;
            }

            await connectWithCookies(psid, psidts);
        }

        function parseNetscapeCookies(content) {
            const lines = content.split('\n');
            let psid = null;
            let psidts = null;

            for (const line of lines) {
                if (line.startsWith('#') || line.trim() === '') continue;
                const parts = line.split('\t');
                if (parts.length >= 7) {
                    const name = parts[6];
                    const value = parts[parts.length - 1];
                    if (name === '__Secure-1PSID') psid = value;
                    if (name === '__Secure-1PSIDTS') psidts = value;
                }
            }

            return { psid, psidts };
        }

        function parseJsonCookies(content) {
            try {
                const data = JSON.parse(content);
                let psid = null;
                let psidts = null;

                const cookies = Array.isArray(data) ? data : (data.cookies || data.data || data.items || [data]);

                for (const cookie of cookies) {
                    const name = cookie.name || cookie.Name;
                    const value = cookie.value || cookie.Value;
                    if (name === '__Secure-1PSID') psid = value;
                    if (name === '__Secure-1PSIDTS') psidts = value;
                }

                return { psid, psidts };
            } catch (e) {
                return null;
            }
        }

        async function parseAndConnect() {
            const content = document.getElementById('cookies-file-content').value.trim();
            if (!content) {
                alert('Please paste the cookies file content');
                return;
            }

            const status = document.getElementById('cookie-status');
            status.textContent = 'Parsing cookies...';

            let result = parseNetscapeCookies(content);
            if (!result.psid) {
                result = parseJsonCookies(content);
            }

            if (result && result.psid) {
                document.getElementById('psid').value = result.psid;
                document.getElementById('psidts').value = result.psidts || '';
                status.textContent = '✅ Parsed! Connecting...';
                await connectWithCookies(result.psid, result.psidts || '');
            } else {
                status.textContent = '❌ Could not find __Secure-1PSID in the cookies content';
            }
        }

        async function sendMessage() {
            const input = document.getElementById('message-input');
            const message = input.value.trim();
            if (!message || !sessionId) return;

            input.value = '';
            document.getElementById('send-btn').disabled = true;

            addMessage('user', message);

            try {
                const url = `/api/message?session_id=${sessionId}&message=${encodeURIComponent(message)}`;
                const response = await fetch(url);
                const data = await response.json();
                if (data.response) {
                    addMessage('assistant', data.response);
                } else {
                    addMessage('assistant', 'Error: ' + (data.error || 'Unknown error'));
                }
            } catch (e) {
                addMessage('assistant', 'Error: ' + e.message);
            }

            document.getElementById('send-btn').disabled = false;
        }

        function addMessage(role, content) {
            const container = document.getElementById('chat-messages');
            const div = document.createElement('div');
            div.className = `message ${role}`;
            div.textContent = content;
            container.appendChild(div);
            container.scrollTop = container.scrollHeight;
        }

        async function newChat() {
            if (!sessionId) return;
            await fetch(`/api/new-chat?session_id=${sessionId}`);
            document.getElementById('chat-messages').innerHTML = '';
        }

        async function saveChat() {
            if (!sessionId) return;
            const name = document.getElementById('chat-name').value.trim();
            if (!name) {
                alert('Please enter a chat name');
                return;
            }
            await fetch(`/api/save-chat?session_id=${sessionId}&name=${encodeURIComponent(name)}`);
            alert('Chat saved!');
        }

        async function loadChat() {
            if (!sessionId) return;
            const response = await fetch(`/api/chat-history?session_id=${sessionId}`);
            const data = await response.json();
            document.getElementById('chat-messages').innerHTML = '';
            data.messages.forEach(msg => addMessage(msg.role, msg.content));
        }

        document.getElementById('message-input').addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
            }
        });
    </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def root():
    return HTMLResponse(content=HTML_TEMPLATE)


@app.get("/api/connect-manual")
async def connect_manual(psid: str, psidts: str = ""):
    """Connect to Gemini using manually entered cookies."""
    try:
        # Create session directly from cookie values
        client = GeminiClient(psid, psidts or "", proxy=None)
        await client.init(timeout=30, auto_close=False, auto_refresh=True)
        chat = client.start_chat()

        # Store session
        session_id = uuid.uuid4().hex
        sessions[session_id] = client
        chat_histories[session_id] = []

        return {"session_id": session_id, "status": "connected"}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e), "status": "error"})


@app.post("/api/connect")
async def connect(file: UploadFile = File(...)):
    """Connect to Gemini using uploaded cookies file."""
    try:
        # Save uploaded file temporarily
        cookies_dir = Path.home() / ".gemini-cli"
        cookies_dir.mkdir(parents=True, exist_ok=True)
        temp_file = cookies_dir / f"temp_{uuid.uuid4().hex}.txt"
        temp_file.write_bytes(await file.read())

        # Parse cookies
        psid, psidts = parse_cookies(temp_file)

        # Create session
        client = GeminiClient(psid, psidts, proxy=None)
        await client.init(timeout=30, auto_close=False, auto_refresh=True)
        chat = client.start_chat()

        # Store session
        session_id = uuid.uuid4().hex
        sessions[session_id] = client
        chat_histories[session_id] = []

        # Cleanup temp file
        temp_file.unlink()

        return {"session_id": session_id, "status": "connected"}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e), "status": "error"})


@app.get("/api/message")
async def send_message(session_id: str, message: str):
    """Send a message and get response."""
    if session_id not in sessions:
        return JSONResponse(status_code=400, content={"error": "Invalid session"})

    try:
        client = sessions[session_id]
        chat = client.chat

        # Stream response
        full_response = ""
        async for chunk in chat.send_message_stream(message):
            full_response += chunk

        # Store in history
        chat_histories[session_id].append({"role": "user", "content": message})
        chat_histories[session_id].append({"role": "assistant", "content": full_response})

        return {"response": full_response}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/new-chat")
async def new_chat(session_id: str):
    """Start a new chat."""
    if session_id not in sessions:
        return JSONResponse(status_code=400, content={"error": "Invalid session"})

    try:
        client = sessions[session_id]
        client.start_chat()
        chat_histories[session_id] = []
        return {"status": "ok"}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/save-chat")
async def save_chat(session_id: str, name: str):
    """Save chat to local storage."""
    if session_id not in sessions:
        return JSONResponse(status_code=400, content={"error": "Invalid session"})

    try:
        chats_dir = Path.home() / ".gemini-cli" / "chats"
        chats_dir.mkdir(parents=True, exist_ok=True)
        chats_file = chats_dir / "chats.json"

        data = {}
        if chats_file.exists():
            data = json.loads(chats_file.read_text(encoding="utf-8"))

        client = sessions[session_id]
        chat = client.chat
        data[name] = {
            "cid": getattr(chat, "cid", ""),
            "metadata": getattr(chat, "metadata", {}),
            "messages": chat_histories[session_id]
        }

        chats_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"status": "ok"}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/chat-history")
async def get_chat_history(session_id: str):
    """Get chat history for session."""
    if session_id not in chat_histories:
        return JSONResponse(status_code=400, content={"error": "Invalid session"})

    return {"messages": chat_histories[session_id]}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
