package org.obk.highlights.model

import kotlin.js.Date

/** Keep a tournament together and order by when it happened, not upload time. */
fun newestTournamentFirst(highlights: List<Highlight>): List<Highlight> {
    fun playedAt(shot: Highlight) = Date.parse(shot.playedAt).takeIf { it.isFinite() } ?: 0.0
    return highlights.groupBy { it.tournamentId }.values
        .sortedByDescending { group -> group.maxOf { playedAt(it) } }
        .flatMap { group -> group.sortedWith(compareByDescending<Highlight> { playedAt(it) }
            .thenByDescending { it.startSeconds }.thenBy { it.id }) }
}

/** Boundary copies provide native touch/wheel scrolling across the wrap. */
fun reelSlots(count: Int): List<Int> = when {
    count <= 0 -> emptyList()
    count == 1 -> listOf(0)
    else -> listOf(count - 1) + (0 until count).toList() + listOf(0)
}

fun canonicalSlot(index: Int, count: Int) = if (count > 1) index + 1 else 0
fun wrappedIndex(index: Int, count: Int) = if (count <= 0) 0 else ((index % count) + count) % count
fun initialShotIndex(shots: List<Highlight>, requestedId: String?) =
    shots.indexOfFirst { it.id == requestedId }.takeIf { it >= 0 } ?: 0
