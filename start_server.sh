#!/bin/bash

# ============================================
# Grocery Inventory System - Server Starter
# LAN Deployment - Offline Mode
# ============================================

echo ""
echo "============================================"
echo "  Grocery Inventory System - Server"
echo "  Starting on Local Area Network..."
echo "============================================"
echo ""

# Get script directory
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

# Check if virtual environment exists
if [ ! -f "venv/bin/activate" ]; then
    echo "ERROR: Virtual environment not found!"
    echo "Please create a virtual environment first."
    echo ""
    exit 1
fi

# Activate virtual environment
source venv/bin/activate

# Check if Django is installed
python -c "import django" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "ERROR: Django is not installed!"
    echo "Please install Django: pip install django"
    echo ""
    exit 1
fi

# Get local IP address
if command -v ip &> /dev/null; then
    LOCAL_IP=$(ip -4 addr show | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | grep -v '127.0.0.1' | head -n1)
elif command -v ifconfig &> /dev/null; then
    LOCAL_IP=$(ifconfig | grep -Eo 'inet (addr:)?([0-9]*\.){3}[0-9]*' | grep -Eo '([0-9]*\.){3}[0-9]*' | grep -v '127.0.0.1' | head -n1)
else
    LOCAL_IP="[YOUR_IP]"
fi

echo ""
echo "Server Configuration:"
echo "--------------------"
echo "Local IP: $LOCAL_IP"
echo "Port: 8000"
echo ""
echo "Access URLs:"
echo "  - From this computer: http://localhost:8000"
echo "  - From other devices: http://$LOCAL_IP:8000"
echo ""
echo "============================================"
echo "  Starting Django Development Server..."
echo "  Press CTRL+C to stop the server"
echo "============================================"
echo ""

# Start Django server
python manage.py runserver 0.0.0.0:8000
