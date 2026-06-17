# Justfile — task runner for the Foundry chat app.
# Run `just` to list recipes. Most recipes operate on the Python backend.

set shell := ["bash", "-uc"]

port := "8000"
backend := "backend"
env_file := "backend/.env"

# Show available recipes.
default:
    @just --list

# First-time setup: prompt for Foundry config, write backend/.env, az login, sync deps.
setup:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -f {{env_file}} ]; then
        echo "✓ {{env_file}} already exists — leaving it untouched."
    else
        echo "Let's connect to Azure AI Foundry."
        if ! az account show >/dev/null 2>&1; then
            echo "Signing in to Azure (az login)…"
            az login >/dev/null
        fi
        echo "Discovering Foundry accounts across your subscriptions…"
        uv run --project utils/ foundry_discovery --env-path {{env_file}} || true
        if [ ! -f {{env_file}} ]; then
            echo "No {{env_file}} was written automatically."
            echo "Please run 'uv run --project utils foundry_discovery' from the repo root and copy the values into {{env_file}}."
        fi
    fi
    echo "Installing Python dependencies…"
    uv run --project backend/ sync    
    echo "✓ Setup complete. Run 'just run' to start."

# Install/refresh Python dependencies from the lockfile.
sync:
    cd {{backend}} && uv sync

# Start the dev server (auto-reload). Runs setup first if there's no .env.
run:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ ! -f "{{env_file}}" ]; then
        echo "No {{env_file}} found — running setup first."
        just setup
    fi
    echo "Let's connect to Azure AI Foundry."
    if ! az account show >/dev/null 2>&1; then
        echo "Signing in to Azure (az login)…"
        az login >/dev/null
    fi    
    cd {{backend}}
    echo {{backend}}
    uv sync
    echo "→ http://localhost:{{port}}"
    uv run uvicorn app:app --reload --port {{port}}

# Start a production-style server (no reload, bind all interfaces).
serve:
    cd {{backend}} && uv sync && uv run uvicorn app:app --host 0.0.0.0 --port {{port}}

# Re-authenticate with Azure (handy when the token expires).
login:
    az login

# Run the offline tests (no Azure needed).
test:
    cd {{backend}} && uv run python test_sse.py && uv run python test_persistence.py

# Lint with ruff (via uvx, no project dependency needed).
lint:
    uvx ruff check {{backend}}

# Format with ruff.
fmt:
    uvx ruff format {{backend}}

# Show the current Foundry config (without secrets).
config:
    @test -f "{{env_file}}" && cat "{{env_file}}" || echo "No {{env_file}} — run 'just setup'."

# Open the app in the default browser (macOS/Linux).
open:
    @( command -v open >/dev/null && open "http://localhost:{{port}}" ) || \
     ( command -v xdg-open >/dev/null && xdg-open "http://localhost:{{port}}" ) || \
     echo "Open http://localhost:{{port}}"

# Delete all server-side conversation history (agent memory).
clear-history:
    rm -rf {{backend}}/.sessions && echo "✓ Cleared server-side conversation history."

# Remove venv, caches, and history (full reset; keeps .env).
clean:
    rm -rf {{backend}}/.venv {{backend}}/__pycache__ {{backend}}/.sessions
    @echo "✓ Cleaned. Run 'just run' to rebuild."
