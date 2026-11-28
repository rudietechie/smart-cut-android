#!/bin/bash
# Initialize git repo and push to GitHub for automated APK builds

set -e

echo "=========================================="
echo "Smart Cut - GitHub Setup for Auto APK Build"
echo "=========================================="
echo ""

# Check if already a git repo
if [ -d ".git" ]; then
    echo "Already a git repository"
else
    echo "Initializing git repository..."
    git init
    git branch -M main
fi

# Create .gitignore
cat > .gitignore << 'EOF'
# Gradle
.gradle/
build/
*/build/
!src/main/assets/python/models/*.onnx
!src/main/assets/python/models/*.tflite
!src/main/assets/python/models/*.csv

# Local config
local.properties
*.iml
.idea/
*.log

# OS
.DS_Store
Thumbs.db

# APKs (we use artifacts)
*.apk
*.aab
EOF

echo "Adding files..."
git add .

echo "Committing..."
git commit -m "Smart Cut Android - Complete project with Setup Wizard, Motovlog mode, Session persistence" || true

echo ""
echo "=========================================="
echo "Next steps to get your APK download link:"
echo "=========================================="
echo ""
echo "1. Create a GitHub repository:"
echo "   - Go to https://github.com/new"
echo "   - Name: smart-cut-android (or your choice)"
echo "   - Public or Private (Actions works on both)"
echo "   - Don't initialize with README (we have one)"
echo ""
echo "2. Push to GitHub (replace YOUR_USERNAME):"
echo "   git remote add origin https://github.com/YOUR_USERNAME/smart-cut-android.git"
echo "   git push -u origin main"
echo ""
echo "3. Enable GitHub Actions:"
echo "   - Go to your repo → Actions tab"
echo "   - Click 'I understand my workflows, go ahead and enable them'"
echo ""
echo "4. Trigger the build:"
echo "   - Go to Actions tab → 'Build Smart Cut APK'"
echo "   - Click 'Run workflow' → 'Run workflow' button"
echo "   - Wait ~10-15 minutes"
echo ""
echo "5. Download APK:"
echo "   - Click the completed workflow run"
echo "   - Scroll down to 'Artifacts' section"
echo "   - Click 'smartcut-debug-apk' to download"
echo "   - Extract ZIP → app-debug.apk"
echo ""
echo "=========================================="
echo "Direct download link format:"
echo "https://github.com/YOUR_USERNAME/smart-cut-android/actions/runs/RUN_ID"
echo "=========================================="