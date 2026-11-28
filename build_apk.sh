#!/bin/bash
# Build script for Smart Cut Android APK

set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "=========================================="
echo "Smart Cut Android APK Builder"
echo "=========================================="

# Check for gradle wrapper
if [ ! -f "gradlew" ]; then
    echo "Generating Gradle wrapper..."
    gradle wrapper --gradle-version 8.2.1
fi

chmod +x gradlew

echo ""
echo "Building Debug APK..."
./gradlew assembleDebug

echo ""
echo "=========================================="
echo "Build Complete!"
echo "=========================================="
echo ""
echo "Debug APK location:"
find app/build/outputs/apk/debug -name "*.apk" -exec ls -lh {} \;

echo ""
echo "To install on connected device:"
echo "  ./gradlew installDebug"
echo ""
echo "To build release APK (requires signing config):"
echo "  ./gradlew assembleRelease"