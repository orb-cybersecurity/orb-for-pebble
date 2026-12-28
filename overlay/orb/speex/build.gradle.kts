// Orb for Pebble: the decoder for the voice audio of a watch, in place of the Maven artifact
// io.github.coredevices.speex:speex, whose AAR carries a prebuilt libspeex_codec.so. It is written in
// Kotlin, after libspeex, and gives the same samples. So there is no native code in it.
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlin.multiplatform)
    alias(libs.plugins.androidKotlinMultiplatformLibrary)
}

kotlin {
    android {
        namespace = "orb.speex"
        compileSdk = libs.versions.android.compileSdk.get().toInt()
        minSdk = libs.versions.android.minSdk.get().toInt()

        compilerOptions {
            jvmTarget.set(JvmTarget.JVM_17)
        }

        withHostTestBuilder {}
    }

    iosArm64()

    iosSimulatorArm64()

    sourceSets {
        getByName("androidHostTest").dependencies {
            implementation(libs.kotlin.test)
            implementation(libs.kotlin.test.junit)
        }
    }
}

tasks.withType<Test>().configureEach {
    // A recording of a watch, made-up streams, and what libspeex decodes both to. The recording
    // (speex-frames.dat, audio-result.pcm) is from github.com/coredevices/kotlin-speex, Apache License 2.0.
    // Not named .bin, because F-Droid's scanner takes every file of that name for a program.
    val data = projectDir.resolve("test-data")
    inputs.files(fileTree(data))
    systemProperty("orb.speex.data", data.absolutePath)
    // More streams of tools/speex_reference: -Porb.speex.streams=FILE
    providers.gradleProperty("orb.speex.streams").orNull?.let {
        inputs.file(it)
        systemProperty("orb.speex.streams", it)
        testLogging.showStandardStreams = true
    }
}
