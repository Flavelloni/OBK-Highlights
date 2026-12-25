package org.obk.highlights.model

import kotlin.test.*

class ReelNavigationTest {
    private fun shot(id: String, tournament: String, date: String, time: Double = 0.0) =
        Highlight(id, "https://media.test/$id.mp4", "https://media.test/$id.jpg", emptyList(),
            listOf("bank"), 5.0, "", "", tournament, date, time, tournament)

    @Test fun latestTournamentsComeFirstDespiteInputOrAlphabeticOrder() {
        val old=shot("old","A older","2026-12-16T17:00:00Z")
        val recent=shot("recent","Z newest","2026-12-19T11:00:00Z")
        assertEquals(listOf("recent","old"),newestTournamentFirst(listOf(old,recent)).map { it.id })
        assertEquals(listOf("Z newest","A older"),Feed(listOf(old,recent),"").tournaments.map { it.name })
    }

    @Test fun tournamentGroupsStayTogetherAndOrderIsDeterministic() {
        val rows=listOf(shot("old","A","2026-12-16"),shot("new-one","B","2026-12-19",20.0),shot("new-two","B","2026-12-19",40.0))
        assertEquals(listOf("new-two","new-one","old"),newestTournamentFirst(rows).map { it.id })
    }

    @Test fun sharedShotCanOpenAnOlderTournamentWithoutReorderingTheFeed() {
        val rows=newestTournamentFirst(listOf(shot("old","A","2026-12-16"),shot("new","B","2026-12-19")))
        assertEquals(1,initialShotIndex(rows,"old"))
        assertEquals(2,canonicalSlot(initialShotIndex(rows,"old"),rows.size))
    }

    @Test fun missingOrRemovedLinkFallsBackToLatest() {
        val rows=listOf(shot("new","B","2026-12-19"))
        assertEquals(0,initialShotIndex(rows,"removed"))
        assertEquals(0,initialShotIndex(emptyList(),null))
    }

    @Test fun boundaryCopiesContinueFromLastToFirstAndBack() {
        assertEquals(listOf(2,0,1,2,0),reelSlots(3))
        assertEquals(0,wrappedIndex(3,3))
        assertEquals(2,wrappedIndex(-1,3))
        assertEquals(1,canonicalSlot(0,3))
    }

    @Test fun emptyAndSingleShotFeedsDoNotNeedCopies() {
        assertEquals(emptyList(),reelSlots(0))
        assertEquals(listOf(0),reelSlots(1))
        assertEquals(0,canonicalSlot(0,1))
        assertEquals(0,wrappedIndex(8,0))
    }
}
