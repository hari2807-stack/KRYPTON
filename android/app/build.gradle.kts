import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

fun syncKryptonRuntime() {
    val repoRoot = rootProject.projectDir.resolve("..").canonicalFile
    val backendSrc = File(repoRoot, "backend")
    val frontendSrc = File(repoRoot, "frontend")
    val pythonDest = File(projectDir, "src/main/python/backend")
    val wwwDest = File(projectDir, "src/main/assets/www")
    if (pythonDest.exists()) pythonDest.deleteRecursively()
    if (wwwDest.exists()) wwwDest.deleteRecursively()
    pythonDest.parentFile.mkdirs()
    wwwDest.mkdirs()
    backendSrc.copyRecursively(pythonDest, overwrite = true)
    pythonDest.walkTopDown().forEach { file ->
        if (file.isDirectory && file.name == "__pycache__") file.deleteRecursively()
        if (file.extension == "pyc") file.delete()
    }
    frontendSrc.copyRecursively(wwwDest, overwrite = true)
}

tasks.register("syncKryptonRuntime") {
    doLast { syncKryptonRuntime() }
}

afterEvaluate {
    tasks.matching { it.name == "preBuild" || it.name.contains("MergeSources", ignoreCase = true) }.configureEach {
        dependsOn("syncKryptonRuntime")
    }
}

android {
    namespace = "com.krypton.jarvis"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.krypton.jarvis"
        minSdk = 26
        targetSdk = 34
        versionCode = 33
        versionName = "33.0.0"
        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("httpx==0.28.1")
        }
    }
}

dependencies {
    implementation("org.jetbrains.kotlin:kotlin-stdlib:1.9.24")
}
