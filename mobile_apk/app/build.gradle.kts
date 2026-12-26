import java.io.File
import java.io.FileInputStream
import java.util.Properties

plugins {
    id("com.android.application")
}

fun loadPropsBomSafe(file: File): Properties = Properties().apply {
    if (file.exists()) {
        val text = file.readText(Charsets.UTF_8).removePrefix("\uFEFF")
        load(text.reader())
    }
}

val versionProps = loadPropsBomSafe(file("version.properties"))
val appVersionCode = (versionProps.getProperty("VERSION_CODE") ?: "1").trim().toInt()
val appVersionName = (versionProps.getProperty("VERSION_NAME") ?: "1.2.0").trim()
val githubReleaseRepo = (versionProps.getProperty("GITHUB_RELEASE_REPO") ?: "").trim()

val keystorePropsFile = rootProject.file("keystore/signing.properties")
val keystoreProps = Properties()
if (keystorePropsFile.exists()) {
    FileInputStream(keystorePropsFile).use { keystoreProps.load(it) }
}

android {
    namespace = "com.neuroyks.companion"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.neuroyks.companion"
        minSdk = 24
        targetSdk = 36
        versionCode = appVersionCode
        versionName = appVersionName
        buildConfigField("String", "GITHUB_RELEASE_REPO", "\"$githubReleaseRepo\"")
    }

    signingConfigs {
        if (keystorePropsFile.exists()) {
            create("release") {
                storeFile = rootProject.file(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
                enableV1Signing = true
                enableV2Signing = true
                enableV3Signing = true
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            if (keystorePropsFile.exists()) {
                signingConfig = signingConfigs.getByName("release")
            }
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
        debug {
            isDebuggable = true
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        buildConfig = true
        aidl = false
        shaders = false
    }

    androidResources {
        // Keep JSON/web assets fast to stream without double compression issues
        noCompress += listOf("pdf", "webp", "png", "jpg")
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

kotlin {
    jvmToolchain(21)
}

dependencies {
    implementation("androidx.core:core-ktx:1.18.0")
    implementation("androidx.activity:activity-ktx:1.13.0")
    implementation("androidx.work:work-runtime-ktx:2.10.2")
}
