import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val signingPropertiesFile = rootProject.file("signing.properties")
val signingProperties = Properties()
if (signingPropertiesFile.isFile) {
    signingPropertiesFile.inputStream().use { signingProperties.load(it) }
}
val hasReleaseSigning = listOf("storeFile", "storePassword", "keyAlias", "keyPassword")
    .all { !signingProperties.getProperty(it).isNullOrBlank() }

android {
    namespace = "com.coherence.sema"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.coherence.sema"
        minSdk = 26
        targetSdk = 34
        // CI passes -PsemaVersionCode=$(git rev-list --count HEAD) so every merge
        // self-increments; the default stays ahead of the first hand-installed build.
        versionCode = (project.findProperty("semaVersionCode") as String?)?.toIntOrNull() ?: 2
        versionName = "0.1." + versionCode
    }
    signingConfigs {
        // CI names the key of the installed app; at home it is the usual ~/.android/debug.keystore.
        System.getenv("SEMA_KEYSTORE")?.let { getByName("debug").storeFile = file(it) }
        if (hasReleaseSigning) {
            create("release") {
                storeFile = file(signingProperties.getProperty("storeFile"))
                storePassword = signingProperties.getProperty("storePassword")
                keyAlias = signingProperties.getProperty("keyAlias")
                keyPassword = signingProperties.getProperty("keyPassword")
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    // The public doors people use: one list for the phone, the Mac and the server.
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("doors"))
    // NUMS and what it reads, built by nums/build.sh.
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("nums/assets"))
    sourceSets["main"].jniLibs.srcDir(layout.buildDirectory.dir("nums/jniLibs"))
    composeOptions { kotlinCompilerExtensionVersion = "1.5.14" }
    packaging {
        jniLibs { useLegacyPackaging = true }
    }
}

val doorList = tasks.register<Copy>("doorList") {
    from(rootProject.file("../../config/doors.json"))
    into(layout.buildDirectory.dir("doors"))
}
val nums = tasks.register<Exec>("nums") {
    val out = layout.buildDirectory.dir("nums")
    inputs.dir(rootProject.file("nums"))
    outputs.dirs(out.map { it.dir("assets") }, out.map { it.dir("jniLibs") })
    if (System.getenv("SEED") != null) outputs.upToDateWhen { false }
    environment("POCKET_VERSION", (findProperty("semaVersionCode") ?: "1").toString())
    inputs.property("version", findProperty("semaVersionCode") ?: "1")
    commandLine(rootProject.file("nums/build.sh").path, out.get().asFile.path)
}
tasks.named("preBuild") { dependsOn(doorList, nums) }

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    val composeBom = platform("androidx.compose:compose-bom:2024.06.00")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.2")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.2")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("androidx.work:work-runtime-ktx:2.9.0")
    // on-device translation + language id for the live-translation transcript (offline once the
    // language model is downloaded once) — the Brazilian member reads the room in Portuguese
    implementation("com.google.mlkit:translate:17.0.3")
    implementation("com.google.mlkit:language-id:17.0.6")
    // knows how the phone moves through a room and how far things are
    implementation("com.google.ar:core:1.44.0")
    // names what is on a picture; its model comes with the app and works without a network
    implementation("com.google.mlkit:image-labeling:17.0.9")
}
