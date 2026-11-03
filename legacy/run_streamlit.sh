#!/bin/bash
# =============================================================================
# Quick Start Script for Streamlit Application
# =============================================================================

echo "========================================"
echo "Mail Document Classifier - Streamlit App"
echo "========================================"
echo ""

# Check if .env file exists
if [ ! -f .env ]; then
    echo "⚠️  Warning: .env file not found!"
    echo "   Please create a .env file with your Azure credentials."
    echo "   See .env.example for required variables."
    echo ""
    read -p "Continue anyway? (y/n) " -n 1 -r
    echo ""
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 1
    fi
fi

# Check if streamlit is installed
if ! command -v streamlit &> /dev/null; then
    echo "📦 Streamlit not found. Installing dependencies..."
    pip install -r requirements.txt
    echo ""
fi

# Start Streamlit app
echo "🚀 Starting Streamlit application..."
echo ""
echo "The app will open in your browser at: http://localhost:8501"
echo ""
echo "Press Ctrl+C to stop the application"
echo ""
echo "========================================"
echo ""

streamlit run streamlit_app.py
