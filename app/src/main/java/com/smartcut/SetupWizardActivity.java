package com.smartcut;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.util.Log;
import android.view.View;
import android.widget.Button;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.chaquo.python.Python;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;

public class SetupWizardActivity extends AppCompatActivity {
    private static final String PREFS_NAME = "SmartCutPrefs";
    private static final String KEY_SETUP_COMPLETE = "setup_complete";
    private static final int PERMISSION_REQUEST_CODE = 100;
    private static final int MANAGE_STORAGE_REQUEST = 101;

    private ProgressBar progressBar;
    private TextView statusText;
    private TextView stepText;
    private Button nextButton;
    private Button retryButton;

    private int currentStep = 0;
    private final String[] steps = {
        "Checking permissions",
        "Extracting AI models",
        "Setting up Python environment",
        "Verifying FFmpeg",
        "Starting server",
        "Setup complete"
    };

    private List<String> requiredPermissions;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_setup_wizard);

        progressBar = findViewById(R.id.setupProgress);
        statusText = findViewById(R.id.statusText);
        stepText = findViewById(R.id.stepText);
        nextButton = findViewById(R.id.nextButton);
        retryButton = findViewById(R.id.retryButton);

        requiredPermissions = getRequiredPermissions();

        nextButton.setOnClickListener(v -> runNextStep());
        retryButton.setOnClickListener(v -> runNextStep());

        // Start with permission check
        runNextStep();
    }

    private List<String> getRequiredPermissions() {
        List<String> perms = new ArrayList<>();
        
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) { // Android 13+
            perms.add(Manifest.permission.READ_MEDIA_VIDEO);
            perms.add(Manifest.permission.READ_MEDIA_IMAGES);
            perms.add(Manifest.permission.POST_NOTIFICATIONS);
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) { // Android 10+
            perms.add(Manifest.permission.READ_EXTERNAL_STORAGE);
            perms.add(Manifest.permission.WRITE_EXTERNAL_STORAGE);
        } else {
            perms.add(Manifest.permission.READ_EXTERNAL_STORAGE);
            perms.add(Manifest.permission.WRITE_EXTERNAL_STORAGE);
        }
        
        perms.add(Manifest.permission.FOREGROUND_SERVICE);
        perms.add(Manifest.permission.WAKE_LOCK);
        
        return perms;
    }

    private void runNextStep() {
        retryButton.setVisibility(View.GONE);
        nextButton.setEnabled(false);
        
        if (currentStep >= steps.length) {
            finishSetup();
            return;
        }

        stepText.setText("Step " + (currentStep + 1) + " of " + steps.length);
        statusText.setText(steps[currentStep]);
        progressBar.setProgress((currentStep * 100) / steps.length);
        progressBar.setIndeterminate(true);

        switch (currentStep) {
            case 0: checkPermissions(); break;
            case 1: extractModels(); break;
            case 2: setupPython(); break;
            case 3: verifyFFmpeg(); break;
            case 4: startServer(); break;
            case 5: finishSetup(); break;
        }
        
        currentStep++;
    }

    private void checkPermissions() {
        List<String> missing = new ArrayList<>();
        for (String perm : requiredPermissions) {
            if (ContextCompat.checkSelfPermission(this, perm) != PackageManager.PERMISSION_GRANTED) {
                missing.add(perm);
            }
        }

        // Check MANAGE_EXTERNAL_STORAGE for Android 11+
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            if (!Environment.isExternalStorageManager()) {
                missing.add("MANAGE_EXTERNAL_STORAGE");
            }
        }

        if (missing.isEmpty()) {
            onStepSuccess();
        } else {
            // Request missing permissions
            String[] permsArray = missing.toArray(new String[0]);
            // Filter out MANAGE_EXTERNAL_STORAGE as it needs special handling
            List<String> normalPerms = new ArrayList<>();
            for (String p : missing) {
                if (!p.equals("MANAGE_EXTERNAL_STORAGE")) {
                    normalPerms.add(p);
                }
            }
            
            if (!normalPerms.isEmpty()) {
                ActivityCompat.requestPermissions(this, 
                    normalPerms.toArray(new String[0]), PERMISSION_REQUEST_CODE);
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                // Only MANAGE_EXTERNAL_STORAGE missing
                requestManageStoragePermission();
            }
        }
    }

    private void requestManageStoragePermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            try {
                Intent intent = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION);
                intent.setData(Uri.parse("package:" + getPackageName()));
                startActivityForResult(intent, MANAGE_STORAGE_REQUEST);
            } catch (Exception e) {
                // Fallback
                Intent intent = new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION);
                startActivityForResult(intent, MANAGE_STORAGE_REQUEST);
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions, @NonNull int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        
        if (requestCode == PERMISSION_REQUEST_CODE) {
            boolean allGranted = true;
            for (int result : grantResults) {
                if (result != PackageManager.PERMISSION_GRANTED) {
                    allGranted = false;
                    break;
                }
            }
            
            if (allGranted) {
                // Check if we still need MANAGE_EXTERNAL_STORAGE
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && !Environment.isExternalStorageManager()) {
                    requestManageStoragePermission();
                } else {
                    onStepSuccess();
                }
            } else {
                onStepFailure("Some permissions were denied. Please grant all permissions in settings.");
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, @androidx.annotation.Nullable Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        
        if (requestCode == MANAGE_STORAGE_REQUEST) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && Environment.isExternalStorageManager()) {
                onStepSuccess();
            } else {
                onStepFailure("Storage management permission is required. Please enable 'Allow management of all files' in settings.");
            }
        }
    }

    private void extractModels() {
        new Thread(() -> {
            try {
                File modelsDir = new File(getFilesDir(), "models");
                if (!modelsDir.exists()) modelsDir.mkdirs();

                String[] modelFiles = {
                    "models/silero_vad.onnx",
                    "models/yamnet.tflite",
                    "models/yamnet_class_map.csv"
                };

                for (String assetPath : modelFiles) {
                    File outFile = new File(modelsDir, new File(assetPath).getName());
                    if (!outFile.exists() || outFile.length() == 0) {
                        copyAsset(assetPath, outFile);
                    }
                }

                runOnUiThread(this::onStepSuccess);
            } catch (Exception e) {
                Log.e("SetupWizard", "Model extraction failed", e);
                runOnUiThread(() -> onStepFailure("Failed to extract AI models: " + e.getMessage()));
            }
        }).start();
    }

    private void copyAsset(String assetPath, File outFile) throws Exception {
        try (InputStream in = getAssets().open(assetPath);
             FileOutputStream out = new FileOutputStream(outFile)) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = in.read(buffer)) != -1) {
                out.write(buffer, 0, read);
            }
        }
    }

    private void setupPython() {
        new Thread(() -> {
            try {
                // Initialize Chaquopy Python
                if (!Python.isStarted()) {
                    Python.start(new com.chaquo.python.android.AndroidPlatform(this));
                }
                
                Python py = Python.getInstance();
                // Verify imports work
                py.getModule("numpy");
                py.getModule("soundfile");
                py.getModule("onnxruntime");
                py.getModule("scipy");
                
                runOnUiThread(this::onStepSuccess);
            } catch (Exception e) {
                Log.e("SetupWizard", "Python setup failed", e);
                runOnUiThread(() -> onStepFailure("Python environment setup failed: " + e.getMessage()));
            }
        }).start();
    }

    private void verifyFFmpeg() {
        new Thread(() -> {
            try {
                // Check if FFmpeg is available via MobileFFmpeg or system
                Process process = Runtime.getRuntime().exec(new String[]{"ffmpeg", "-version"});
                int exitCode = process.waitFor();
                
                if (exitCode == 0) {
                    runOnUiThread(this::onStepSuccess);
                } else {
                    // Try MobileFFmpeg
                    try {
                        Class.forName("com.arthenica.mobileffmpeg.FFmpeg");
                        runOnUiThread(this::onStepSuccess);
                    } catch (ClassNotFoundException e) {
                        runOnUiThread(() -> onStepFailure("FFmpeg not found. Please install MobileFFmpeg or ensure ffmpeg is in PATH."));
                    }
                }
            } catch (Exception e) {
                Log.e("SetupWizard", "FFmpeg verification failed", e);
                runOnUiThread(() -> onStepFailure("FFmpeg verification failed: " + e.getMessage()));
            }
        }).start();
    }

    private void startServer() {
        new Thread(() -> {
            try {
                Python py = Python.getInstance();
                py.getModule("app").callAttr("run_server");
                
                // Give server time to start
                Thread.sleep(3000);
                
                runOnUiThread(this::onStepSuccess);
            } catch (Exception e) {
                Log.e("SetupWizard", "Server start failed", e);
                runOnUiThread(() -> onStepFailure("Failed to start server: " + e.getMessage()));
            }
        }).start();
    }

    private void finishSetup() {
        // Mark setup complete
        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        prefs.edit().putBoolean(KEY_SETUP_COMPLETE, true).apply();

        progressBar.setProgress(100);
        progressBar.setIndeterminate(false);
        statusText.setText("Setup complete! Launching Smart Cut...");
        stepText.setText("Done");

        Toast.makeText(this, "Setup complete! Welcome to Smart Cut.", Toast.LENGTH_LONG).show();

        // Launch main activity
        Intent intent = new Intent(this, MainActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK | Intent.FLAG_ACTIVITY_NEW_TASK);
        startActivity(intent);
        finish();
    }

    private void onStepSuccess() {
        progressBar.setIndeterminate(false);
        nextButton.setEnabled(true);
        nextButton.setText(currentStep < steps.length - 1 ? "Next" : "Finish");
        retryButton.setVisibility(View.GONE);
    }

    private void onStepFailure(String message) {
        progressBar.setIndeterminate(false);
        statusText.setText("Error: " + message);
        nextButton.setEnabled(false);
        retryButton.setVisibility(View.VISIBLE);
        retryButton.setText("Retry");
        
        new AlertDialog.Builder(this)
            .setTitle("Setup Error")
            .setMessage(message)
            .setPositiveButton("Retry", (d, w) -> runNextStep())
            .setNegativeButton("Cancel", (d, w) -> finish())
            .setCancelable(false)
            .show();
    }

    public static boolean isSetupComplete(Activity activity) {
        SharedPreferences prefs = activity.getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        return prefs.getBoolean(KEY_SETUP_COMPLETE, false);
    }
}