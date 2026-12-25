import com.varabyte.kobweb.gradle.application.util.configAsKobwebApplication
import org.jetbrains.kotlin.gradle.targets.js.nodejs.NodeJsEnvSpec
import org.jetbrains.kotlin.gradle.targets.js.nodejs.NodeJsPlugin
import kotlinx.html.link
import kotlinx.html.meta

plugins {
    alias(libs.plugins.kotlin.multiplatform)
    alias(libs.plugins.compose.compiler)
    alias(libs.plugins.kobweb.application)
}
group = "org.obk.highlights"
version = "1.0.0"
rootProject.allprojects {
    plugins.withType<NodeJsPlugin> {
        project.extensions.configure<NodeJsEnvSpec> { version.set("24.13.0") }
    }
}
kobweb {
    app {
        index {
            description.set("The long pots, banks and kicks from Oslo Biljardklubb. Watch the latest match highlights and find your own shots.")
            faviconPath.set("/favicon.svg")
            head.add {
                link(rel = "stylesheet", href = "${basePath}styles.css")
                meta(name = "theme-color", content = "#0b100f")
            }
        }
    }
}
kotlin {
    configAsKobwebApplication("obkhighlights")
    js {
        browser {
            testTask { useKarma { useChromeHeadless() } }
        }
    }
    sourceSets {
        jsMain.dependencies {
            implementation(libs.compose.runtime)
            implementation(libs.compose.html.core)
            implementation(libs.kobweb.core)
            implementation(libs.kobweb.silk)
            implementation(libs.silk.icons.fa)
        }
        jsTest.dependencies { implementation(kotlin("test")) }
    }
}
