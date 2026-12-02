"""Streamlit web interface for Google Gemini via gemini-webapi."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Generator

import streamlit as st
from gemini_webapi import GeminiClient

from .cookies import parse_cookies

# Page config
try:
    st.set_page_config(
        page_title="Gemini Web",
        page_icon="💬",
        layout="wide",
        initial_sidebar_state="expanded"
    )
except Exception as e:
    pass  # Already set

# Constants
CHATS_DIR = Path.home() / ".gemini-cli" / "chats"
OUTPUT_DIR = Path("gemini_output")
COOKIES_DIR = Path.home() / ".gemini-cli"

# Initialize session state
if "session" not in st.session_state:
    st.session_state.session = None
if "messages" not in st.session_state:
    st.session_state.messages = []
if "cookies_file" not in st.session_state:
    st.session_state.cookies_file = None
if "model" not in st.session_state:
    st.session_state.model = None
if "temporary" not in st.session_state:
    st.session_state.temporary = False
if "attached_files" not in st.session_state:
    st.session_state.attached_files = []
if "generated_files" not in st.session_state:
    st.session_state.generated_files = []


def create_gemini_session(cookies_path: str) -> GeminiClient:
    """Create a Gemini session from cookies file."""
    psid, psidts = parse_cookies(cookies_path)
    client = GeminiClient(psid, psidts, proxy=None)
    return client


async def init_session(cookies_path: str) -> bool:
    """Initialize the Gemini session."""
    try:
        client = create_gemini_session(cookies_path)
        await client.init(timeout=30, auto_close=False, auto_refresh=True)
        st.session_state.session = client
        if st.session_state.model:
            resolved = client.resolve_model(st.session_state.model)
            st.session_state.model = getattr(resolved, "model_name", st.session_state.model)
        return True
    except Exception as e:
        st.error(f"Failed to initialize session: {e}")
        return False


def start_new_chat():
    """Start a new chat."""
    if st.session_state.session:
        kwargs = {}
        if st.session_state.model:
            kwargs["model"] = st.session_state.model
        st.session_state.session.start_chat(**kwargs)
        st.session_state.messages = []
        st.session_state.attached_files = []
        st.session_state.generated_files = []


def get_available_models() -> list[str]:
    """Get list of available models."""
    if not st.session_state.session:
        return []
    try:
        models = st.session_state.session.list_models() or []
        return [m.model_name for m in models if getattr(m, "is_available", True)]
    except Exception:
        return []


def save_chat(name: str) -> bool:
    """Save current chat to local storage."""
    if not st.session_state.session:
        return False
    try:
        CHATS_DIR.mkdir(parents=True, exist_ok=True)
        chats_file = CHATS_DIR / "chats.json"
        data = {}
        if chats_file.exists():
            data = json.loads(chats_file.read_text(encoding="utf-8"))
        chat = st.session_state.session.chat
        data[name] = {
            "cid": getattr(chat, "cid", ""),
            "metadata": getattr(chat, "metadata", {}),
            "model": st.session_state.model
        }
        chats_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception as e:
        st.error(f"Failed to save chat: {e}")
        return False


def list_saved_chats() -> dict:
    """List saved chats."""
    chats_file = CHATS_DIR / "chats.json"
    if not chats_file.exists():
        return {}
    try:
        return json.loads(chats_file.read_text(encoding="utf-8"))
    except Exception:
        return {}


def resume_chat(name: str) -> bool:
    """Resume a saved chat."""
    data = list_saved_chats()
    entry = data.get(name)
    if not entry:
        return False
    try:
        if entry.get("model"):
            st.session_state.model = entry["model"]
        st.session_state.session.start_chat(metadata=entry.get("metadata"))
        st.session_state.messages = []
        return True
    except Exception as e:
        st.error(f"Failed to resume chat: {e}")
        return False


def send_message_sync(client: GeminiClient, prompt: str, files: list[str]) -> str:
    """Send message synchronously using run_until_complete."""
    async def send():
        kwargs = {"temporary": st.session_state.temporary}
        if files:
            kwargs["files"] = files
        chat = client.chat
        full = ""
        async for chunk in chat.send_message_stream(prompt, **kwargs):
            full += chunk
        return full

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(send())
    finally:
        loop.close()


# --- Sidebar ---
with st.sidebar:
    st.title("🎛️ Settings")

    # Cookies Management
    st.header("🍪 Cookies")
    cookies_method = st.radio("Method:", ["Upload File", "Manual Input"])

    if cookies_method == "Upload File":
        uploaded_cookies = st.file_uploader(
            "Upload cookies file",
            type=["txt", "json"],
            help="Export cookies from gemini.google.com (Netscape or JSON format)"
        )
        if uploaded_cookies:
            temp_cookies = COOKIES_DIR / "uploaded_cookies.txt"
            temp_cookies.write_bytes(uploaded_cookies.getvalue())
            st.session_state.cookies_file = temp_cookies
            st.success("Cookies file uploaded!")
            if st.button("Connect with uploaded cookies"):
                if asyncio.run(init_session(temp_cookies)):
                    start_new_chat()
                    st.rerun()
    else:
        psid = st.text_input("__Secure-1PSID", type="password")
        psidts = st.text_input("__Secure-1PSIDTS (optional)", type="password")
        if st.button("Save & Connect"):
            COOKIES_DIR.mkdir(parents=True, exist_ok=True)
            manual_cookies = COOKIES_DIR / "manual_cookies.txt"
            lines = [
                "# Netscape HTTP Cookie File",
                f".google.com\tTRUE\t/\tTRUE\t0\t__Secure-1PSID\t{psid}",
            ]
            if psidts:
                lines.append(f".google.com\tTRUE\t/\tTRUE\t0\t__Secure-1PSIDTS\t{psidts}")
            manual_cookies.write_text("\n".join(lines) + "\n", encoding="utf-8")
            st.session_state.cookies_file = manual_cookies
            if asyncio.run(init_session(manual_cookies)):
                start_new_chat()
                st.rerun()

    # Connection Status
    if st.session_state.session:
        st.success("✅ Connected to Gemini")
    else:
        st.warning("⚠️ Not connected")

    # Model Selection
    st.header("🤖 Model")
    if st.session_state.session:
        models = get_available_models()
        current_model = st.selectbox(
            "Select Model",
            options=["Default"] + models,
            index=0 if st.session_state.model is None else (models.index(st.session_state.model) + 1 if st.session_state.model in models else 0)
        )
        if current_model != "Default":
            st.session_state.model = current_model
            if st.button("Apply Model (New Chat)"):
                start_new_chat()
                st.rerun()
        else:
            st.session_state.model = None

    # Temporary Mode
    st.header("⚡ Temporary Mode")
    st.session_state.temporary = st.checkbox(
        "Temporary chats (not saved to Gemini history)",
        value=st.session_state.temporary
    )

    # Chat Management
    st.header("💾 Chat Management")
    if st.button("🆕 New Chat"):
        start_new_chat()
        st.rerun()

    # Save Chat
    chat_name = st.text_input("Save chat as:", placeholder="my-chat")
    if st.button("Save Chat"):
        if chat_name:
            if save_chat(chat_name):
                st.success(f"Chat saved as '{chat_name}'")
        else:
            st.warning("Enter a chat name")

    # Resume Chat
    saved_chats = list_saved_chats()
    if saved_chats:
        chat_to_resume = st.selectbox("Resume chat:", options=list(saved_chats.keys()))
        if st.button("Resume"):
            if resume_chat(chat_to_resume):
                st.success(f"Resumed '{chat_to_resume}'")
                st.rerun()

    # Generated Files
    if st.session_state.generated_files:
        st.header("📁 Generated Files")
        for file_path in st.session_state.generated_files:
            file_path = Path(file_path)
            if file_path.exists():
                with open(file_path, "rb") as f:
                    st.download_button(
                        label=f"⬇️ {file_path.name}",
                        data=f,
                        file_name=file_path.name,
                        mime="application/octet-stream"
                    )


# --- Main Chat Interface ---
st.title("💬 Gemini Web Client")

if not st.session_state.session:
    st.info("👈 Please configure cookies in the sidebar to connect to Gemini")
else:
    # File Upload (Drag & Drop)
    st.header("📎 Attach Files")
    uploaded_files = st.file_uploader(
        "Drag & drop files here or click to upload",
        accept_multiple_files=True,
        help="Files will be attached to your next message"
    )

    # Display chat history
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if "files" in msg:
                for f in msg["files"]:
                    st.caption(f"📎 {f}")

    # Chat input
    if prompt := st.chat_input("Type your message..."):
        # Handle attached files
        attached_paths = []
        if uploaded_files:
            for uploaded_file in uploaded_files:
                temp_dir = OUTPUT_DIR
                temp_dir.mkdir(parents=True, exist_ok=True)
                temp_path = temp_dir / uploaded_file.name
                with open(temp_path, "wb") as f:
                    f.write(uploaded_file.getvalue())
                attached_paths.append(str(temp_path))
                st.session_state.generated_files.append(str(temp_path))

        # Add user message to history
        st.session_state.messages.append({
            "role": "user",
            "content": prompt,
            "files": [Path(p).name for p in attached_paths] if attached_paths else None
        })

        # Display user message
        with st.chat_message("user"):
            st.markdown(prompt)
            if attached_paths:
                for p in attached_paths:
                    st.caption(f"📎 {Path(p).name}")

        # Stream response
        with st.chat_message("assistant"):
            with st.spinner("Gemini is thinking..."):
                full_response = send_message_sync(st.session_state.session, prompt, attached_paths)
            st.markdown(full_response)

            # Save assistant response
            st.session_state.messages.append({
                "role": "assistant",
                "content": full_response
            })

        # Clear uploaded files after sending
        uploaded_files = None
        st.session_state.attached_files = []

# --- Footer ---
st.markdown("---")
st.caption("Gemini Web Client - Built with Streamlit & gemini-webapi")
