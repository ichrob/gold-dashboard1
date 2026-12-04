plugins {
    id("com.android.application") version "8.7.3"
    id("com.chaquo.python") version "17.2.0"
}
android {
    namespace = "ch.bob.researchlab"
    compileSdk = 35
    defaultConfig {
        applicationId = "ch.bob.researchlab"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "offline-lab"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    sourceSets.getByName("main").assets.srcDir("build/generated/research/assets")
}
chaquopy {
    defaultConfig {
        version = "3.11"
        buildPython("python3.11")
        pip { install("tzdata==2026.6") }
    }
    sourceSets.getByName("main") {
        srcDir("build/generated/research/python")
    }
}
dependencies {
    androidTestImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}
