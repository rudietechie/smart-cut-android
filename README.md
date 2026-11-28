# Smart Cut Android App

Android app wrapper for Smart Cut video editor. Runs the Python backend in a foreground service and displays the Web UI in a WebView.

## Features
- **Background Python server** - Runs on localhost:8080 via foreground service
- **WebView UI** - Full Smart Cut web interface in native app
- **Storage permissions** - Handles Android 10+ scoped storage, Android 13+ media permissions
- **File picker integration** - Upload videos directly from gallery
- **Session persistence** - Settings survive app restarts via localStorage
- **Motovlog mode** - Adaptive noise floor for wind/engine noise

## Requirements
- Android 7.0 (API 24) or higher
- Java 17+ for building
- Android SDK 34
- Gradle 8.2+

## Building the APK

### Option 1: Android Studio (Recommended)
1. Open Android Studio
2. Select "Open an Existing Project"
3. Navigate to `smart-cut-android` folder
4. Wait for Gradle sync
5. Build → Build Bundle(s) / APK(s) → Build APK(s)

### Option 2: Command Line
```bash
cd smart-cut-android

# Generate gradle wrapper (first time only)
gradle wrapper --gradle-version 8.2.1

# Make gradlew executable
chmod +x gradlew

# Build debug APK
./gradlew assembleDebug

# Build release APK (requires signing config)
./gradlew assembleRelease
```

### Option 3: GitHub Actions (CI/CD)
The repository includes a GitHub Actions workflow for automatic APK building.

## Output
- Debug APK: `app/build/outputs/apk/debug/app-debug.apk`
- Release APK: `app/build/outputs/apk/release/app-release.apk`

## Installation
1. Transfer APK to Android device
2. Enable "Install unknown apps" for your file manager/browser
3. Tap APK to install
4. Grant all requested permissions on first launch

## Permissions Requested
| Permission | Purpose |
|------------|---------|
| `READ_EXTERNAL_STORAGE` / `READ_MEDIA_VIDEO` | Access videos in DCIM/Reels |
| `WRITE_EXTERNAL_STORAGE` | Save exported videos |
| `MANAGE_EXTERNAL_STORAGE` (Android 11+) | Full filesystem access for video processing |
| `FOREGROUND_SERVICE` | Keep Python server running in background |
| `POST_NOTIFICATIONS` (Android 13+) | Show background server notification |
| `INTERNET` | Localhost WebView communication |

## Architecture
```
┌─────────────────────────────────────┐
│         Android App Process         │
├─────────────────────────────────────┤
│  MainActivity (WebView)             │
│  ├── Loads http://localhost:8080    │
│  ├── Handles file uploads           │
│  └── Requests permissions           │
├─────────────────────────────────────┤
│  PythonService (Foreground)         │
│  ├── Runs ThreadingHTTPServer       │
│  ├── Serves Web UI + API            │
│  └── Keeps alive with notification  │
├─────────────────────────────────────┤
│  Chaquopy Python Runtime            │
│  ├── app.py (HTTP server + API)     │
│  ├── analyzer.py (Silero VAD + YAMNet)│
│  └── editor.py (FFmpeg wrapper)     │
└─────────────────────────────────────┘
```

## Python Dependencies (bundled)
- numpy
- soundfile
- onnxruntime
- scipy
- tflite-runtime

## Models Required
Place these in `app/src/main/assets/python/models/`:
- `silero_vad.onnx` - Silero VAD model
- `yamnet.tflite` - YAMNet audio classifier
- `yamnet_class_map.csv` - YAMNet labels

## Troubleshooting

### "Could not find gradle-wrapper.jar"
Run `gradle wrapper` in the project root.

### Python module not found
Ensure `requirements.txt` is in `app/src/main/assets/python/` and rebuild.

### FFmpeg not found
The app uses system FFmpeg. On Android, you may need to bundle FFmpeg binary or use a wrapper.

### WebView shows "Connection refused"
Wait 3-5 seconds after app launch for Python server to start. Check notification shade for server status.

## License
MIT