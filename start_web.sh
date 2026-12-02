#!/usr/bin/env bash
# Start the Gemini Web Interface on port 800

cd "$(dirname "$0")"

# Check if streamlit is installed
if ! python -c "import streamlit" 2>/dev/null; then
    echo "Installing dependencies..."
    pip install -e . --user
fi

# Disable usage stats
export STREAMLIT_SERVER_GATHER_USAGE_STATS=false

# Start streamlit on port 8001 (800 is busy)
echo "Starting Gemini Web Interface on http://localhost:8001"
streamlit run src/gemini_cli/web_app.py --server.port 8001 --server.address 0.0.0.0
