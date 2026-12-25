# Keep JS bridge methods intact if minification is ever turned on
-keepattributes JavascriptInterface
-keepclassmembers class com.neuroyks.companion.AndroidBridge {
    @android.webkit.JavascriptInterface <methods>;
}
