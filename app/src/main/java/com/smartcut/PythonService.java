package com.smartcut;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.IBinder;
import androidx.annotation.Nullable;
import androidx.core.app.NotificationCompat;
import com.chaquo.python.Python;
import com.chaquo.python.PyObject;

public class PythonService extends Service {
    private static final String CHANNEL_ID = "SmartCutServiceChannel";
    private static final int NOTIFICATION_ID = 1001;
    private PyObject serverModule;
    private PyObject serverThread;
    private boolean isRunning = false;

    @Override
    public void onCreate() {
        super.onCreate();
        createNotificationChannel();
        startForeground(NOTIFICATION_ID, createNotification());
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (!isRunning) {
            startPythonServer();
            isRunning = true;
        }
        return START_STICKY;
    }

    private void startPythonServer() {
        try {
            Python py = Python.getInstance();
            // Import the app module
            serverModule = py.getModule("app");
            
            // Start the server in a background thread
            PyObject threading = py.getModule("threading");
            serverThread = threading.callAttr("Thread", serverModule.callAttr("run_server"));
            serverThread.callAttr("daemon", true);
            serverThread.callAttr("start");
            
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(
                CHANNEL_ID,
                "Smart Cut Background Server",
                NotificationManager.IMPORTANCE_LOW
            );
            channel.setDescription("Running Smart Cut video processing server");
            NotificationManager manager = getSystemService(NotificationManager.class);
            manager.createNotificationChannel(channel);
        }
    }

    private Notification createNotification() {
        Intent intent = new Intent(this, MainActivity.class);
        PendingIntent pendingIntent = PendingIntent.getActivity(
            this, 0, intent, PendingIntent.FLAG_IMMUTABLE);

        return new NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Smart Cut Running")
            .setContentText("Video processing server active on localhost:8080")
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentIntent(pendingIntent)
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build();
    }

    @Override
    public void onDestroy() {
        super.onDestroy();
        isRunning = false;
        try {
            if (serverModule != null) {
                serverModule.callAttr("shutdown_server");
            }
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}