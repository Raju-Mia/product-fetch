#!/bin/bash

SCRIPT="product_scraper_csv.py"
CONFIG_FILE="config.json"
VENV_DIR="venv"

# Find python
PY=$(command -v python3 || command -v python)
if [ -z "$PY" ]; then
  echo "❌ Python not found. Please install Python 3 first."
  exit 1
fi

print_usage() {
  echo "Usage: ./run.sh [option] [optional: link] [optional: format] [optional: pages]"
  echo "  (no args) = Run automatically using $CONFIG_FILE"
  echo "  1         = Setup (create venv + install requirements)"
  echo "  2         = Download using $CONFIG_FILE (or pass custom link/format/pages)"
  echo "  3         = Quick test (1 page only, uses $CONFIG_FILE URL or passed link)"
  echo "  4         = Setup + Download using $CONFIG_FILE"
  echo "  5         = Reinstall requirements"
  echo ""
  echo "Examples:"
  echo "  ./run.sh 1"
  echo "  ./run.sh"
  echo "  ./run.sh 2"
  echo "  ./run.sh 2 \"https://chocolateshopbd.com/product-category/chocolate/amul/\" both all"
  echo "  ./run.sh 3"
}

# ---------- helpers ----------
activate_venv() {
  if [ -n "$VIRTUAL_ENV" ]; then
    return 0
  elif [ -f "$VENV_DIR/bin/activate" ]; then
    source "$VENV_DIR/bin/activate"          # Linux / Mac
  elif [ -f "$VENV_DIR/Scripts/activate" ]; then
    source "$VENV_DIR/Scripts/activate"      # Windows (Git Bash)
  else
    echo "❌ Virtual environment not found. Run: ./run.sh 1"
    exit 1
  fi
}

setup() {
  if [ ! -d "$VENV_DIR" ]; then
    echo "🐍 Creating virtual environment..."
    "$PY" -m venv "$VENV_DIR" || { echo "❌ Failed to create venv"; exit 1; }
  fi
  activate_venv

  if [ ! -f requirements.txt ]; then
    echo "📝 Creating requirements.txt..."
    printf "requests>=2.31.0\nbeautifulsoup4>=4.12.0\n" > requirements.txt
  fi

  echo "📦 Installing requirements..."
  pip install --upgrade pip -q
  pip install -r requirements.txt || { echo "❌ Install failed"; exit 1; }
  echo "✅ Setup complete."
}

check_script() {
  if [ ! -f "$SCRIPT" ]; then
    echo "❌ $SCRIPT not found in this folder."
    exit 1
  fi
}

run_with_config() {
  # $1 = optional link, $2 = optional format (json|csv|both), $3 = optional pages (1|all|N|start-end)
  check_script
  activate_venv

  ARGS=(--config "$CONFIG_FILE")
  if [ -n "$1" ]; then
    ARGS+=("$1")
  fi
  if [ -n "$2" ]; then
    ARGS+=(--format "$2")
  fi
  if [ -n "$3" ]; then
    ARGS+=(--pages "$3")
  fi
  if [ -n "$DELAY" ]; then
    ARGS+=(--delay "$DELAY")
  fi

  python "$SCRIPT" "${ARGS[@]}"
}

MODE="${1:-2}"

case "$MODE" in
  -h|--help|help)
    print_usage
    ;;
  1)
    setup
    ;;
  2)
    echo "🚀 Downloading products (using $CONFIG_FILE)..."
    run_with_config "$2" "$3" "$4" || exit $?
    echo "📄 Done. Check data/download/ folder."
    ;;
  3)
    echo "🧪 Quick test (1 page only)..."
    run_with_config "$2" "$3" "1" || exit $?
    echo "📄 Done. Check data/download/ folder."
    ;;
  4)
    setup
    echo "🚀 Downloading products (using $CONFIG_FILE)..."
    run_with_config "$2" "$3" "$4" || exit $?
    echo "📄 Done. Check data/download/ folder."
    ;;
  5)
    activate_venv
    echo "📦 Installing requirements..."
    pip install -r requirements.txt
    ;;
  *)
    echo "❌ Invalid option: $MODE"
    print_usage
    exit 1
    ;;
esac
