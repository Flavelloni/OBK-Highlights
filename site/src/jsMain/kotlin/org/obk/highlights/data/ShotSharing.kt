package org.obk.highlights.data

import com.varabyte.kobweb.navigation.BasePath
import kotlinx.browser.window
import kotlinx.coroutines.await
import org.obk.highlights.model.Highlight
import kotlin.js.Promise

fun requestedShotId(): String? = js("new URLSearchParams(window.location.search).get('shot')") as? String

fun encodeShareText(value: String): String = js("encodeURIComponent(value)") as String

fun highlightShareUrl(shotId: String): String =
    "${window.location.origin}${BasePath.prependTo("/")}?shot=${encodeShareText(shotId)}"

fun updateHighlightUrl(shotId: String) {
    val nextUrl = highlightShareUrl(shotId)
    if (window.location.href != nextUrl) window.history.replaceState(null, "", nextUrl)
}

fun highlightShareTitle(shot: Highlight) =
    "${shot.players.joinToString(" vs ") { it.name }} | OBK Highlights"

fun nativeSharingAvailable(): Boolean = js("typeof navigator.share === 'function'") as Boolean

suspend fun shareNative(shot: Highlight) {
    val payload = js("({})")
    payload.title = highlightShareTitle(shot)
    payload.url = highlightShareUrl(shot.id)
    (window.navigator.asDynamic().share(payload) as Promise<dynamic>).await()
}

suspend fun copyHighlightUrl(shotId: String) {
    val clipboard = window.navigator.asDynamic().clipboard
    if (clipboard == null) error("Select and copy the link below.")
    (clipboard.writeText(highlightShareUrl(shotId)) as Promise<dynamic>).await()
}
