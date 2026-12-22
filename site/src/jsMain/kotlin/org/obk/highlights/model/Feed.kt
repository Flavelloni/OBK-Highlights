package org.obk.highlights.model

data class Player(val id: String, val name: String, val imageUrl: String?, val profileUrl: String?)
data class Highlight(
    val id: String,
    val videoUrl: String,
    val posterUrl: String,
    val players: List<Player>,
    val tags: List<String>,
    val duration: Double,
    val sourceUrl: String,
    val matchUrl: String,
    val tournament: String,
    val playedAt: String,
    val startSeconds: Double,
)
data class Feed(val highlights: List<Highlight>, val updatedAt: String, val musicUrl: String?) {
    val players get() = highlights.flatMap { it.players }.distinctBy { it.id }.sortedBy { it.name.lowercase() }
}
