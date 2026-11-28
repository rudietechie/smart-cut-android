package com.smartcut;

import android.app.Application;
import android.content.Context;
import com.chaquo.python.Python;

public class SmartCutApplication extends Application {
    private static Context appContext;

    @Override
    public void onCreate() {
        super.onCreate();
        appContext = this;
        
        // Initialize Chaquopy Python
        if (!Python.isStarted()) {
            Python.start(new com.chaquo.python.android.AndroidPlatform(this));
        }
    }

    public static Context getAppContext() {
        return appContext;
    }
}