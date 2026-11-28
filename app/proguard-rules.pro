# ProGuard rules for Smart Cut
-keep class com.chaquo.python.** { *; }
-keep class com.smartcut.** { *; }
-keepclassmembers class * {
    native <methods>;
}