package org.obk.highlights.components.sections

import androidx.compose.runtime.*
import com.varabyte.kobweb.compose.foundation.layout.*
import com.varabyte.kobweb.compose.ui.Modifier
import com.varabyte.kobweb.compose.ui.attrsModifier
import com.varabyte.kobweb.compose.ui.styleModifier
import com.varabyte.kobweb.silk.components.forms.Button
import com.varabyte.kobweb.silk.components.navigation.Link
import com.varabyte.kobweb.silk.components.icons.fa.*
import com.varabyte.kobweb.silk.components.text.SpanText
import org.jetbrains.compose.web.dom.Video
import org.obk.highlights.components.widgets.PlayerAvatar
import org.obk.highlights.model.Highlight
import org.w3c.dom.HTMLVideoElement

@Composable
fun HighlightReel(shot: Highlight, index: Int, total: Int, active: Boolean, nearby: Boolean, slot: Int, warm: Boolean, onShare: () -> Unit) {
    var video by remember(shot.id) { mutableStateOf<HTMLVideoElement?>(null) }
    var paused by remember(shot.id) { mutableStateOf(false) }
    var loading by remember(shot.id) { mutableStateOf(true) }
    var failed by remember(shot.id) { mutableStateOf(false) }
    var progress by remember(shot.id) { mutableStateOf(0.0) }
    DisposableEffect(active, video) {
        val v = video
        if (active && v != null) { v.muted = true; v.play().catch { paused = true; loading = false; null } }
        else v?.pause()
        onDispose { v?.pause() }
    }
    Column(Modifier.attrsModifier { classes("highlight-reel"); attr("data-index", index.toString()); attr("data-slot", slot.toString()); attr("data-id", shot.id); attr("data-active", active.toString()) }) {
        Row(Modifier.attrsModifier { classes("reel-topline") }) {
            Row(Modifier.attrsModifier { classes("shot-tags") }) {
                shot.tags.forEach { tag -> SpanText(when (tag) { "bank" -> "BANK SHOT"; "kick" -> "KICK SHOT"; else -> "LONG POT" }, Modifier.attrsModifier { classes("shot-tag") }) }
            }
            SpanText("${(index + 1).toString().padStart(2, '0')} / ${total.toString().padStart(2, '0')}", Modifier.attrsModifier { classes("reel-number") })
        }
        Box(Modifier.attrsModifier { classes("video-stage") }) {
            // Native Video is needed for browser playback; Compose wrappers own the layout and controls.
            Video(attrs = {
                classes("highlight-video"); if (nearby || active) attr("poster", shot.posterUrl)
                if (nearby || active) attr("src", shot.videoUrl)
                attr("preload", if (active || warm) "auto" else if (nearby) "metadata" else "none")
                attr("muted", ""); attr("playsinline", ""); attr("loop", "")
                attr("aria-label", "${shot.tags.joinToString()} from ${shot.players.joinToString(" versus ") { it.name }}")
                ref { v -> video = v; v.muted = true; onDispose { v.pause(); video = null } }
                addEventListener("playing") { loading = false; paused = false; failed = false }
                addEventListener("waiting") { loading = true }
                addEventListener("pause") { paused = true }
                addEventListener("error") { failed = true; loading = false }
                addEventListener("timeupdate") { val v = it.target as? HTMLVideoElement; if (v != null && v.duration > 0) progress = v.currentTime / v.duration }
                onClick { val v = video; if (v != null) { if (v.paused) v.play().catch { null } else v.pause() } }
            })
            if (active && (paused || loading || failed)) {
                Button(onClick = { val v = video; if (v != null) { if (failed) { v.load(); failed = false }; v.play().catch { null } } },
                    modifier = Modifier.attrsModifier { classes("play-overlay"); attr("aria-label", if (failed) "Retry video" else "Play highlight") }) {
                    if (loading && !failed) FaSpinner(Modifier.attrsModifier { classes("spin") }) else FaPlay()
                }
            }
        }
        Column(Modifier.attrsModifier { classes("reel-caption") }) {
            SpanText(shot.tournament, Modifier.attrsModifier { classes("tournament-name"); attr("role", "heading"); attr("aria-level", "2") })
            Row(Modifier.attrsModifier { classes("match-players") }) {
                shot.players.forEachIndexed { i, player ->
                    if (i > 0) SpanText("vs", Modifier.attrsModifier { classes("versus") })
                    Row(Modifier.attrsModifier { classes("match-player") }) {
                        PlayerAvatar(player)
                        SpanText(player.name)
                    }
                }
            }
            Row(Modifier.attrsModifier { classes("reel-links") }) {
                SpanText(shot.playedAt.take(10), Modifier.attrsModifier { classes("match-date") })
                Button(onClick = { onShare() }, modifier = Modifier.attrsModifier { classes("share-shot"); attr("aria-label", "Share this shot"); attr("aria-haspopup", "dialog") }) { FaShare(); SpanText("Share") }
                if (shot.sourceUrl.isNotEmpty()) Link(shot.sourceUrl, modifier = Modifier.attrsModifier { attr("target", "_blank"); attr("rel", "noopener noreferrer"); classes("source-link") }) { SpanText("Full match"); FaArrowUpRightFromSquare() }
                if (shot.matchUrl.isNotEmpty()) Link(shot.matchUrl, modifier = Modifier.attrsModifier { attr("target", "_blank"); attr("rel", "noopener noreferrer"); classes("source-link") }) { SpanText("SportBlox") }
            }
        }
        Box(Modifier.attrsModifier { classes("progress-track"); attr("aria-hidden", "true") }) {
            Box(Modifier.styleModifier { property("width", "${(progress * 100).coerceIn(0.0, 100.0)}%") }.attrsModifier { classes("progress-fill") })
        }
    }
}
