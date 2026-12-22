package org.obk.highlights.pages

import androidx.compose.runtime.*
import com.varabyte.kobweb.core.Page
import com.varabyte.kobweb.compose.foundation.layout.*
import com.varabyte.kobweb.compose.ui.Modifier
import com.varabyte.kobweb.compose.ui.attrsModifier
import com.varabyte.kobweb.silk.components.forms.Button
import com.varabyte.kobweb.silk.components.icons.fa.*
import com.varabyte.kobweb.silk.components.text.SpanText
import kotlinx.browser.document
import kotlinx.browser.window
import org.obk.highlights.components.layouts.AppLayout
import org.obk.highlights.components.sections.FilterPanel
import org.obk.highlights.components.sections.HighlightReel
import org.obk.highlights.data.loadFeed
import org.obk.highlights.model.Feed
import org.w3c.dom.HTMLAudioElement
import org.w3c.dom.HTMLElement
import org.w3c.dom.events.KeyboardEvent

@Page
@Composable
fun HomePage() {
    var feed by remember { mutableStateOf<Feed?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var retry by remember { mutableStateOf(0) }
    var player by remember { mutableStateOf<String?>(null) }
    var category by remember { mutableStateOf<String?>(null) }
    var tournament by remember { mutableStateOf<String?>(null) }
    var filtersOpen by remember { mutableStateOf(false) }
    var active by remember { mutableStateOf(0) }
    var musicOn by remember { mutableStateOf(false) }
    val audio = remember { (document.createElement("audio") as HTMLAudioElement).apply { loop = true; volume = 0.22; preload = "none" } }
    val shots = remember(feed, player, category, tournament) { feed?.highlights.orEmpty().filter { h -> (player == null || h.players.any { it.id == player }) && (category == null || category in h.tags) && (tournament == null || tournament == h.tournamentId) } }
    fun move(delta: Int) {
        val index = (active + delta).coerceIn(0, (shots.size - 1).coerceAtLeast(0))
        val target = document.querySelector(".highlight-reel[data-index='$index']") as? HTMLElement
        target?.asDynamic()?.scrollIntoView(js("({behavior:'smooth',block:'start'})"))
    }
    LaunchedEffect(retry) {
        error = null
        try { feed = loadFeed() } catch (e: Throwable) { error = e.message ?: "Unable to load highlights." }
    }
    LaunchedEffect(feed) { feed?.musicUrl?.let { audio.src = it } }
    DisposableEffect(shots) {
        active = 0
        val root = document.getElementById("reels")
        root?.scrollTop = 0.0
        val callback: (dynamic, dynamic) -> Unit = { entries, _ ->
            val count = entries.length as Int
            for (i in 0 until count) { val entry = entries[i]; if (entry.isIntersecting == true && (entry.intersectionRatio as Double) >= 0.6) active = ((entry.target as HTMLElement).getAttribute("data-index") ?: "0").toInt() }
        }
        val options = js("({threshold: [0.6]})"); options.root = root
        val observer = js("new IntersectionObserver(callback, options)")
        val elements = document.querySelectorAll(".highlight-reel")
        for (i in 0 until elements.length) observer.observe(elements.item(i))
        onDispose { observer.disconnect() }
    }
    DisposableEffect(active, shots, filtersOpen) {
        val handler: (org.w3c.dom.events.Event) -> Unit = { e ->
            val key = e as KeyboardEvent
            val tag = (key.target as? HTMLElement)?.tagName
            if (!filtersOpen && tag !in listOf("INPUT", "BUTTON")) when (key.key) {
                "ArrowDown", "PageDown" -> { key.preventDefault(); move(1) }
                "ArrowUp", "PageUp" -> { key.preventDefault(); move(-1) }
                "Home" -> { key.preventDefault(); move(-active) }
            }
        }
        window.addEventListener("keydown", handler)
        onDispose { window.removeEventListener("keydown", handler) }
    }
    DisposableEffect(Unit) { onDispose { audio.pause() } }
    DisposableEffect(musicOn, active) {
        val visible: (org.w3c.dom.events.Event) -> Unit = {
            if (document.asDynamic().hidden == true) { audio.pause(); document.querySelectorAll("video").asDynamic().forEach(js("v => v.pause()")) }
            else { if (musicOn) audio.play().catch { null }; (document.querySelector(".highlight-reel[data-index='$active'] video") as? org.w3c.dom.HTMLVideoElement)?.play()?.catch { null } }
        }
        document.addEventListener("visibilitychange", visible)
        onDispose { document.removeEventListener("visibilitychange", visible) }
    }
    val label = feed?.players?.find { it.id == player }?.name?.substringBefore(' ') ?: "Filters"
    val filterActive = player != null || category != null || tournament != null
    AppLayout(label, filterActive, musicOn, { filtersOpen = true }, {
        if (musicOn) { audio.pause(); musicOn = false } else if (audio.src.isNotEmpty()) { audio.play().then { musicOn = true }.catch { musicOn = false; null } }
    }, { player = null; category = null; tournament = null; move(-active) }) {
        Box(Modifier.attrsModifier { classes("reels-shell") }) {
            Column(Modifier.attrsModifier { classes("reels"); id("reels"); attr("tabindex", "0"); attr("aria-label", "Oslo Biljardklubb highlights") }) {
                when {
                    error != null -> Column(Modifier.attrsModifier { classes("empty-state") }) {
                        SpanText("A short break.", Modifier.attrsModifier { classes("empty-title") }); SpanText(error!!)
                        Button(onClick = { retry++ }) { SpanText("Try again") }
                    }
                    feed == null -> Column(Modifier.attrsModifier { classes("empty-state") }) {
                        FaSpinner(Modifier.attrsModifier { classes("spin", "loading-icon") }); SpanText("Bringing the table to you.")
                    }
                    shots.isEmpty() -> Column(Modifier.attrsModifier { classes("empty-state") }) {
                        FaFilm(); SpanText(if (filterActive) "No highlights with these filters yet." else "The next great shot is on its way.", Modifier.attrsModifier { classes("empty-title") })
                        SpanText(if (feed!!.highlights.isEmpty()) "New match highlights will appear here when published." else "Try another player, tournament or shot type.")
                        if (feed!!.highlights.isNotEmpty()) Button(onClick = { player = null; category = null; tournament = null }) { SpanText("Clear filters") }
                    }
                    else -> shots.forEachIndexed { index, shot -> key(shot.id) { HighlightReel(shot, index, shots.size, index == active && !filtersOpen, kotlin.math.abs(index - active) <= 1) } }
                }
            }
            if (shots.isNotEmpty()) Column(Modifier.attrsModifier { classes("reel-navigation") }) {
                Button(onClick = { move(-1) }, modifier = Modifier.attrsModifier { classes("icon-button"); attr("aria-label", "Previous highlight"); if (active == 0) attr("disabled", "") }) { FaChevronUp() }
                Button(onClick = { move(1) }, modifier = Modifier.attrsModifier { classes("icon-button"); attr("aria-label", "Next highlight"); if (active == shots.lastIndex) attr("disabled", "") }) { FaChevronDown() }
                SpanText("SCROLL", Modifier.attrsModifier { classes("scroll-label") })
            }
        }
    }
    if (filtersOpen) FilterPanel(feed?.players.orEmpty(), feed?.tournaments.orEmpty(), player, category, tournament,
        { player = it }, { category = it }, { tournament = it }, { filtersOpen = false })
}
