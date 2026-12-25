package org.obk.highlights.components.widgets

import androidx.compose.runtime.*
import com.varabyte.kobweb.compose.foundation.layout.*
import com.varabyte.kobweb.compose.ui.Modifier
import com.varabyte.kobweb.compose.ui.attrsModifier
import com.varabyte.kobweb.silk.components.forms.Button
import com.varabyte.kobweb.silk.components.icons.fa.*
import com.varabyte.kobweb.silk.components.navigation.Link
import com.varabyte.kobweb.silk.components.text.SpanText
import kotlinx.coroutines.launch
import kotlinx.browser.document
import kotlinx.browser.window
import org.w3c.dom.HTMLElement
import org.w3c.dom.events.KeyboardEvent
import org.obk.highlights.data.*
import org.obk.highlights.model.Highlight

@Composable
fun ShareSheet(shot: Highlight, onClose: () -> Unit) {
    val scope = rememberCoroutineScope()
    var copied by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    val url = highlightShareUrl(shot.id)
    val title = highlightShareTitle(shot)
    DisposableEffect(Unit) {
        val previousFocus = document.activeElement as? HTMLElement
        val app = document.querySelector(".app")
        app?.setAttribute("inert", "")
        (document.querySelector("[aria-label='Close share sheet']") as? HTMLElement)?.focus()
        val keys: (org.w3c.dom.events.Event) -> Unit = { event ->
            val key = event as KeyboardEvent
            if (key.key == "Escape") { key.preventDefault(); onClose() }
            if (key.key == "Tab") {
                val items = document.querySelectorAll(".share-dialog button, .share-dialog a[href], .share-dialog [tabindex='0']")
                val first = items.item(0) as? HTMLElement
                val last = items.item(items.length-1) as? HTMLElement
                if (key.shiftKey && document.activeElement == first) { key.preventDefault(); last?.focus() }
                else if (!key.shiftKey && document.activeElement == last) { key.preventDefault(); first?.focus() }
            }
        }
        window.addEventListener("keydown", keys)
        onDispose { window.removeEventListener("keydown", keys); app?.removeAttribute("inert"); previousFocus?.focus() }
    }
    Box(Modifier.attrsModifier { classes("share-backdrop"); onClick { onClose() } }) {
        Column(Modifier.attrsModifier { classes("share-dialog"); attr("role", "dialog"); attr("aria-modal", "true"); attr("aria-labelledby", "share-title"); onClick { it.stopPropagation() } }) {
          Column(Modifier.attrsModifier { classes("share-sheet") }) {
            Row(Modifier.attrsModifier { classes("share-heading") }) {
                SpanText("Share this shot", Modifier.attrsModifier { id("share-title") })
                Button(onClick = { onClose() }, modifier = Modifier.attrsModifier { classes("icon-button"); attr("aria-label", "Close share sheet") }) { FaXmark() }
            }
            SpanText(shot.players.joinToString(" vs ") { it.name }, Modifier.attrsModifier { classes("share-match") })
            SpanText(url, Modifier.attrsModifier { classes("share-url"); attr("tabindex", "0") })
            Row(Modifier.attrsModifier { classes("share-actions") }) {
                Button(onClick = { scope.launch {
                    try { copyHighlightUrl(shot.id); copied = true; message = "Link copied" }
                    catch (_: Throwable) { message = "Select the link above to copy it." }
                } }, modifier = Modifier.attrsModifier { classes("share-option") }) {
                    if (copied) FaCheck() else FaCopy(); SpanText(if (copied) "Copied" else "Copy link")
                }
                if (nativeSharingAvailable()) Button(onClick = { scope.launch {
                    try { shareNative(shot) }
                    catch (error: Throwable) { if (error.asDynamic().name != "AbortError") message = "Use Copy link to share this shot." }
                } }, modifier = Modifier.attrsModifier { classes("share-option") }) { FaShare(); SpanText("Share") }
                Link("https://wa.me/?text=${encodeShareText("$title $url")}", modifier = Modifier.attrsModifier { classes("share-option"); attr("target", "_blank"); attr("rel", "noopener noreferrer") }) { FaComment(); SpanText("WhatsApp") }
                Link("mailto:?subject=${encodeShareText(title)}&body=${encodeShareText(url)}", modifier = Modifier.attrsModifier { classes("share-option") }) { FaEnvelope(); SpanText("Email") }
            }
            SpanText(message, Modifier.attrsModifier { classes("share-status"); attr("role", "status"); attr("aria-live", "polite") })
          }
        }
    }
}
