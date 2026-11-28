#!/bin/bash

# ============================================
# LAN Deployment Setup Script
# Grocery Inventory System
# ============================================

echo ""
echo "============================================"
echo "  LAN Deployment Setup"
echo "  Grocery Inventory System"
echo "============================================"
echo ""

# Get script directory
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

# Step 1: Create/Activate virtual environment
echo "[1/5] Setting up virtual environment..."
if [ ! -f "venv/bin/activate" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
    if [ $? -ne 0 ]; then
        echo "ERROR: Failed to create virtual environment!"
        exit 1
    fi
fi
source venv/bin/activate

# Step 2: Install Django
echo ""
echo "[2/5] Installing Django..."
python -c "import django" 2>/dev/null
if [ $? -ne 0 ]; then
    pip install django
    if [ $? -ne 0 ]; then
        echo "ERROR: Failed to install Django!"
        exit 1
    fi
else
    echo "Django is already installed."
fi

# Step 3: Run migrations
echo ""
echo "[3/5] Running database migrations..."
python manage.py migrate
if [ $? -ne 0 ]; then
    echo "WARNING: Migration had issues, but continuing..."
fi

# Step 4: Collect static files
echo ""
echo "[4/5] Collecting static files..."
python manage.py collectstatic --noinput
if [ $? -ne 0 ]; then
    echo "WARNING: Static file collection had issues, but continuing..."
fi

# Step 5: System check
echo ""
echo "[5/5] Running system check..."
python manage.py check
if [ $? -ne 0 ]; then
    echo "WARNING: System check found issues. Please review."
else
    echo "System check passed!"
fi

# Get IP address
echo ""
echo "============================================"
echo "  Setup Complete!"
echo "============================================"
echo ""

if command -v ip &> /dev/null; then
    LOCAL_IP=$(ip -4 addr show | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | grep -v '127.0.0.1' | head -n1)
elif command -v ifconfig &> /dev/null; then
    LOCAL_IP=$(ifconfig | grep -Eo 'inet (addr:)?([0-9]*\.){3}[0-9]*' | grep -Eo '([0-9]*\.){3}[0-9]*' | grep -v '127.0.0.1' | head -n1)
else
    LOCAL_IP="[YOUR_IP]"
fi

echo "Next Steps:"
echo "1. Create admin user: python manage.py createsuperuser"
echo "2. Start server: ./start_server.sh"
echo "3. Access from: http://$LOCAL_IP:8000"
echo ""
echo "============================================"
echo ""
