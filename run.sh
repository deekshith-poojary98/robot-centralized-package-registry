#!/bin/bash

# Quick start script for Robot Framework Library Registry

echo "🤖 Robot Framework Library Registry - Phase 1"
echo "=============================================="
echo ""

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Install dependencies
echo "Installing dependencies..."
pip install -q -r requirements.txt

echo ""
echo "✅ Setup complete!"
echo ""
echo "Next steps:"
echo "1. Copy .env.example → .env and set MONGODB_URI / MONGODB_DB"
echo "   (same Atlas URI pattern as movie-tracker; DB name: rf_registry)"
echo ""
echo "2. Optional — migrate old SQLite data:"
echo "   python scripts/migrate_sqlite_to_mongo.py --clear"
echo ""
echo "3. Run the crawler:"
echo "   python backend/crawler.py"
echo ""
echo "4. Start the web server:"
echo "   python app.py"
echo ""
echo "5. Open http://localhost:5001 in your browser"
echo ""
