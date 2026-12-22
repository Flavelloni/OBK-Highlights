package org.obk.highlights.data

import com.varabyte.kobweb.navigation.BasePath
import kotlinx.browser.window
import kotlinx.coroutines.await
import org.obk.highlights.model.*

private fun safeUrl(value: dynamic): String? {
    val s = value as? String ?: return null
    return s.takeIf { it.startsWith("https://") || it.startsWith("/") && !it.startsWith("//") }
}
private suspend fun json(url: String): dynamic {
    val response = window.fetch(url, js("({cache: 'no-cache'})")).await()
    if (!response.ok) error("The highlights could not be loaded. Please try again.")
    return JSON.parse<dynamic>(response.text().await())
}
suspend fun loadFeed(): Feed {
    val config = json(BasePath.prependTo("/config.json"))
    val feedUrl = safeUrl(config.feedUrl) ?: error("Highlights are being prepared.")
    val data = json(feedUrl)
    require(data.schemaVersion == 1) { "Please reload to update OBK Highlights." }
    val highlights = (data.highlights as Array<dynamic>).mapNotNull { h ->
        val video = safeUrl(h.videoUrl) ?: return@mapNotNull null
        val poster = safeUrl(h.posterUrl) ?: return@mapNotNull null
        val players = (h.players as Array<dynamic>).map { p ->
            Player(p.id as String, p.name as String, safeUrl(p.imageUrl), safeUrl(p.profileUrl))
        }
        Highlight(h.id as String, video, poster, players, (h.tags as Array<String>).toList(),
            (h.duration as Number).toDouble(), safeUrl(h.sourceUrl) ?: "", safeUrl(h.matchUrl) ?: "",
            h.tournament as String, h.playedAt as String, (h.startSeconds as Number).toDouble(),
            h.tournamentId as? String ?: h.tournament as String)
    }
    return Feed(highlights, data.updatedAt as? String ?: "", safeUrl(config.musicUrl) ?: safeUrl(data.musicUrl))
}
