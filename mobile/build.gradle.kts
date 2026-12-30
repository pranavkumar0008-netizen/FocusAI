plugins {
    id("com.android.application") version "9.5.3" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.4.21" apply false
}

// OneDrive locks generated folders, so Windows builds happen outside the project.
System.getenv("LOCALAPPDATA")?.let { local ->
    allprojects {
        layout.buildDirectory.set(file("$local/FocusAI-build/android/${project.name}"))
    }
}
