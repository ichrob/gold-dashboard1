plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python") version "17.2.0"
}

// These values are supplied only to the trusted, manually triggered release
// workflow. A public debug/PR build never has a signing key and cannot overwrite
// a signed release. No signing material belongs in this repository.
val bobStoreFile = System.getenv("BOB_ANDROID_SIGNING_STORE_FILE")
val bobStorePassword = System.getenv("BOB_ANDROID_SIGNING_STORE_PASSWORD")
val bobKeyAlias = System.getenv("BOB_ANDROID_SIGNING_KEY_ALIAS")
val bobKeyPassword = System.getenv("BOB_ANDROID_SIGNING_KEY_PASSWORD")
val bobHasSigning = listOf(bobStoreFile, bobStorePassword, bobKeyAlias, bobKeyPassword)
    .all { !it.isNullOrBlank() }

android {
    namespace = "ch.bob.degirocompanion"
    compileSdk = 35
    // Required for BuildConfig.DEBUG: lab APK must never submit real orders.
    buildFeatures { buildConfig = true }

    defaultConfig {
        // The permanent user app: do not change between releases.
        // It installs alongside previously built test apps on first adoption.
        applicationId = "ch.bob.degirocompanion.stable"
        minSdk = 26
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
        targetSdk = 35
        versionCode = System.getenv("BOB_ANDROID_VERSION_CODE")?.toIntOrNull()
            ?.takeIf { it in 16..2100000000 } ?: 16
        versionName = "1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        manifestPlaceholders["bobAppLabel"] = "Bob – Handy"
    }
    signingConfigs {
        if (bobHasSigning) {
            create("bobStable") {
                storeFile = file(bobStoreFile!!)
                storePassword = bobStorePassword!!
                keyAlias = bobKeyAlias!!
                keyPassword = bobKeyPassword!!
            }
        }
    }
    buildTypes {
        getByName("debug") {
            // Disposable lab app only. Never suggest GitHub debug artifacts as
            // updates to the signed permanent app.
            applicationIdSuffix = ".voicetest"
            versionNameSuffix = "-lab"
            manifestPlaceholders["bobAppLabel"] = "Bob: Android-Labor (Test)"
        }
        getByName("release") {
            isMinifyEnabled = false
            if (bobHasSigning) {
                signingConfig = signingConfigs.getByName("bobStable")
            }
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    testOptions.unitTests.all {
        it.systemProperty("bob.repoRoot", rootProject.projectDir.parentFile.absolutePath)
        it.inputs.file(rootProject.projectDir.parentFile.resolve("testdata/owner_product_evidence_v1.json"))
        it.inputs.file(rootProject.projectDir.parentFile.resolve("testdata/owner_cloudflare_config_v1.json"))
    }
}

dependencies {
    // Bundled on-device OCR model: no image is uploaded to an OCR server.
    implementation("com.google.mlkit:text-recognition:16.0.1")
    testImplementation("junit:junit:4.13.2")
    // Real JSON types in JVM contract tests; production keeps Android's JSONObject.
    testImplementation("org.json:json:20260814")
    androidTestImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.3.0")
}

val researchModules = listOf(
    "gold_context_research.py", "gold_indicator_research.py", "gold_intraday_research.py",
    "gold_opportunity_research.py", "gold_paired_structure_research.py", "gold_product_research.py",
    "gold_research_center.py", "gold_research_forward.py", "gold_research_offline_core.py",
    "gold_research_validation.py"
)
val researchSources = tasks.register<Sync>("prepareResearchSources") {
    from(rootProject.projectDir.parentFile) { include(researchModules) }
    into(layout.buildDirectory.dir("generated/research/python"))
}
chaquopy {
    defaultConfig {
        version = "3.11"
        val pythonCache = System.getenv("RUNNER_TOOL_CACHE")?.let { file(it).resolve("Python") }
        val cached = pythonCache?.listFiles()?.filter { it.name.startsWith("3.11.") }
            ?.sortedByDescending { it.name.substringAfterLast('.').toIntOrNull() ?: 0 }
            ?.map { it.resolve("x64/bin/python3.11") }?.firstOrNull { it.canExecute() }
        buildPython(cached?.absolutePath ?: "python3.11")
        pip { install("tzdata==2026.6") }
    }
    sourceSets.getByName("main") { srcDir(layout.buildDirectory.dir("generated/research/python").get().asFile) }
}
tasks.matching { it.name.contains("Python") }
    .configureEach { dependsOn(researchSources) }
