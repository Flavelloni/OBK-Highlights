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
import org.obk.highlights.data.requestedShotId
import org.obk.highlights.data.updateHighlightUrl
import org.obk.highlights.components.widgets.ShareSheet
import org.obk.highlights.model.*
import kotlinx.coroutines.delay
import org.w3c.dom.HTMLVideoElement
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
    var activeSlot by remember { mutableStateOf(0) }
    var initialId by remember { mutableStateOf(requestedShotId()) }
    var sharedShot by remember { mutableStateOf<Highlight?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    val shots = remember(feed, player, category, tournament) { feed?.highlights.orEmpty().filter { h -> (player == null || h.players.any { it.id == player }) && (category == null || category in h.tags) && (tournament == null || tournament == h.tournamentId) } }
    val slots = remember(shots) { reelSlots(shots.size) }
    val active = slots.getOrNull(activeSlot) ?: 0
    fun showSlot(slot: Int, smooth: Boolean = true) {
        val root = document.getElementById("reels") ?: return
        val target = root.querySelector(".highlight-reel[data-slot='$slot']") ?: return
        val options = js("({})")
        options.top = root.scrollTop + target.getBoundingClientRect().top - root.getBoundingClientRect().top
        options.behavior = if (smooth && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) "smooth" else "instant"
        root.asDynamic().scrollTo(options)
    }
    fun move(delta: Int) {
        if (shots.size < 2) return
        var from = activeSlot
        if (from == 0 || from == slots.lastIndex) {
            from = canonicalSlot(active, shots.size)
            showSlot(from, smooth = false)
        }
        val target = if (delta == 1 || delta == -1) from + delta else canonicalSlot(wrappedIndex(active + delta, shots.size), shots.size)
        showSlot(target)
    }
    LaunchedEffect(retry) {
        error = null
        try { feed = loadFeed() } catch (e: Throwable) { error = e.message ?: "Unable to load highlights." }
    }
    DisposableEffect(shots) {
        val root = document.getElementById("reels") ?: return@DisposableEffect onDispose {}
        if (shots.isEmpty()) return@DisposableEffect onDispose {}
        val start = initialShotIndex(shots, initialId)
        if (initialId != null && shots.none { it.id == initialId }) notice = "That shot is no longer available. Showing the latest highlights."
        initialId = null
        var visibleSlot = canonicalSlot(start, shots.size)
        activeSlot = visibleSlot
        showSlot(visibleSlot, smooth = false)
        updateHighlightUrl(shots[start].id)
        var timer = 0
        fun settle() {
            if (shots.size < 2 || (visibleSlot != 0 && visibleSlot != slots.lastIndex)) return
            val from = root.querySelector(".highlight-reel[data-slot='$visibleSlot']") ?: return
            if (kotlin.math.abs(from.getBoundingClientRect().top-root.getBoundingClientRect().top) > 2) return
            val canonical = canonicalSlot(slots[visibleSlot], shots.size)
            val target = root.querySelector(".highlight-reel[data-slot='$canonical']") ?: return
            val sourceVideo = from.querySelector("video") as? HTMLVideoElement
            val targetVideo = target.querySelector("video") as? HTMLVideoElement
            if (sourceVideo != null && targetVideo != null && targetVideo.readyState >= 1) targetVideo.currentTime = sourceVideo.currentTime
            visibleSlot = canonical
            activeSlot = canonical
            showSlot(canonical, smooth = false)
        }
        val scrolling: (org.w3c.dom.events.Event) -> Unit = {
            window.clearTimeout(timer)
            timer = window.setTimeout({ settle() }, 180)
        }
        val settled: (org.w3c.dom.events.Event) -> Unit = { settle() }
        val callback: (dynamic, dynamic) -> Unit = { entries, _ ->
            val count = entries.length as Int
            for (i in 0 until count) {
                val entry = entries[i]
                if (entry.isIntersecting == true && (entry.intersectionRatio as Double) >= 0.6) {
                    visibleSlot = ((entry.target as HTMLElement).getAttribute("data-slot") ?: "0").toInt()
                    activeSlot = visibleSlot
                    updateHighlightUrl(shots[slots[visibleSlot]].id)
                }
            }
        }
        val options = js("({threshold: [0.6]})"); options.root = root
        val observer = js("new IntersectionObserver(callback, options)")
        val elements = document.querySelectorAll(".highlight-reel")
        for (i in 0 until elements.length) observer.observe(elements.item(i))
        root.addEventListener("scroll", scrolling)
        root.addEventListener("scrollend", settled)
        onDispose { observer.disconnect(); window.clearTimeout(timer); root.removeEventListener("scroll", scrolling); root.removeEventListener("scrollend", settled) }
    }
    LaunchedEffect(notice) { if (notice != null) { delay(5000); notice = null } }
    DisposableEffect(activeSlot, shots, filtersOpen, sharedShot) {
        val handler: (org.w3c.dom.events.Event) -> Unit = { e ->
            val key = e as KeyboardEvent
            val tag = (key.target as? HTMLElement)?.tagName
            if (!filtersOpen && sharedShot == null && tag !in listOf("INPUT", "BUTTON", "TEXTAREA", "SELECT")) when (key.key) {
                "ArrowDown", "PageDown" -> { key.preventDefault(); move(1) }
                "ArrowUp", "PageUp" -> { key.preventDefault(); move(-1) }
                "Home" -> { key.preventDefault(); showSlot(canonicalSlot(0, shots.size), smooth = false) }
            }
        }
        window.addEventListener("keydown", handler)
        onDispose { window.removeEventListener("keydown", handler) }
    }
    DisposableEffect(activeSlot, filtersOpen, sharedShot) {
        val visible: (org.w3c.dom.events.Event) -> Unit = {
            if (document.asDynamic().hidden == true) { document.querySelectorAll("video").asDynamic().forEach(js("v => v.pause()")) }
            else if (!filtersOpen && sharedShot == null) { (document.querySelector(".highlight-reel[data-slot='$activeSlot'] video") as? HTMLVideoElement)?.play()?.catch { null } }
        }
        document.addEventListener("visibilitychange", visible)
        onDispose { document.removeEventListener("visibilitychange", visible) }
    }
    val label = feed?.players?.find { it.id == player }?.name?.substringBefore(' ') ?: "Filters"
    val filterActive = player != null || category != null || tournament != null
    AppLayout(label, filterActive, { filtersOpen = true }, { player = null; category = null; tournament = null; showSlot(canonicalSlot(0, shots.size), smooth = false) }) {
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
                    else -> slots.forEachIndexed { slot, index -> key("$slot:${shots[index].id}") {
                        val twin = (slot == canonicalSlot(0, shots.size) && activeSlot >= slots.lastIndex-1) ||
                            (slot == canonicalSlot(shots.lastIndex, shots.size) && activeSlot <= 1)
                        HighlightReel(shots[index], index, shots.size, slot == activeSlot && !filtersOpen && sharedShot == null,
                            kotlin.math.abs(slot-activeSlot) <= 1 || twin, slot, twin) { sharedShot = shots[index] }
                    } }
                }
            }
            if (shots.isNotEmpty()) Column(Modifier.attrsModifier { classes("reel-navigation") }) {
                Button(onClick = { move(-1) }, modifier = Modifier.attrsModifier { classes("icon-button"); attr("aria-label", "Previous highlight"); if (shots.size < 2) attr("disabled", "") }) { FaChevronUp() }
                Button(onClick = { move(1) }, modifier = Modifier.attrsModifier { classes("icon-button"); attr("aria-label", "Next highlight"); if (shots.size < 2) attr("disabled", "") }) { FaChevronDown() }
                SpanText("SCROLL", Modifier.attrsModifier { classes("scroll-label") })
            }
            notice?.let { SpanText(it, Modifier.attrsModifier { classes("reel-notice"); attr("role", "status") }) }
        }
    }
    if (filtersOpen) FilterPanel(feed?.players.orEmpty(), feed?.tournaments.orEmpty(), player, category, tournament,
        { player = it }, { category = it }, { tournament = it }, { filtersOpen = false })
    sharedShot?.let { shot -> ShareSheet(shot) { sharedShot = null } }
}
