package org.obk.highlights.components.sections

import androidx.compose.runtime.*
import com.varabyte.kobweb.compose.foundation.layout.*
import com.varabyte.kobweb.compose.ui.Modifier
import com.varabyte.kobweb.compose.ui.attrsModifier
import com.varabyte.kobweb.silk.components.forms.Button
import com.varabyte.kobweb.silk.components.icons.fa.*
import com.varabyte.kobweb.silk.components.text.SpanText
import org.jetbrains.compose.web.dom.Input
import org.jetbrains.compose.web.dom.Select
import org.jetbrains.compose.web.dom.Option
import org.jetbrains.compose.web.dom.Text
import org.jetbrains.compose.web.attributes.selected
import org.jetbrains.compose.web.attributes.InputType
import org.jetbrains.compose.web.attributes.placeholder
import org.jetbrains.compose.web.attributes.value
import org.obk.highlights.components.widgets.PlayerAvatar
import org.obk.highlights.model.Player
import org.obk.highlights.model.Tournament

@Composable
fun FilterPanel(players: List<Player>, tournaments: List<Tournament>, player: String?, category: String?, tournament: String?,
                onPlayer: (String?) -> Unit, onCategory: (String?) -> Unit, onTournament: (String?) -> Unit, onClose: () -> Unit) {
    var search by remember { mutableStateOf("") }
    DisposableEffect(Unit) {
        val handler: (org.w3c.dom.events.Event) -> Unit = { e -> if ((e as org.w3c.dom.events.KeyboardEvent).key == "Escape") onClose() }
        kotlinx.browser.window.addEventListener("keydown", handler)
        onDispose { kotlinx.browser.window.removeEventListener("keydown", handler) }
    }
    Box(Modifier.attrsModifier { classes("filter-backdrop"); onClick { onClose() } })
    Column(Modifier.attrsModifier { classes("filter-panel"); attr("role", "dialog"); attr("aria-modal", "true"); attr("aria-label", "Find your highlights") }) {
        Row(Modifier.attrsModifier { classes("panel-heading") }) {
            Column { SpanText("YOUR TABLE. YOUR MOMENT.", Modifier.attrsModifier { classes("eyebrow") }); SpanText("Find your highlights", Modifier.attrsModifier { classes("panel-title") }) }
            Button(onClick = { onClose() }, modifier = Modifier.attrsModifier { classes("icon-button"); attr("aria-label", "Close filters") }) { FaXmark() }
        }
        Row(Modifier.attrsModifier { classes("category-list") }) {
            listOf(null to "All shots", "long-pot" to "Long pots", "bank" to "Banks", "kick" to "Kicks").forEach { (id, label) ->
                Button(onClick = { onCategory(id) }, modifier = Modifier.attrsModifier { classes("category"); if (id == category) classes("selected"); attr("aria-pressed", (id == category).toString()) }) { SpanText(label) }
            }
        }
        Column(Modifier.attrsModifier { classes("tournament-filter") }) {
            SpanText("Tournament", Modifier.attrsModifier { classes("filter-label"); id("tournament-label") })
            // Native select supplies phone-native selection and keyboard semantics;
            // this Silk version has no equivalent select wrapper.
            Box(Modifier.attrsModifier { classes("select-shell") }) {
                Select(attrs = {
                    classes("tournament-select"); attr("aria-labelledby", "tournament-label")
                    onChange { onTournament(it.value?.takeIf { value -> value.isNotEmpty() }) }
                }) {
                    Option("", attrs = { if (tournament == null) selected() }) { Text("All tournaments") }
                    tournaments.forEach { t -> Option(t.id, attrs = { if (tournament == t.id) selected() }) { Text(t.name) } }
                }
                FaChevronDown(Modifier.attrsModifier { classes("select-chevron"); attr("aria-hidden", "true") })
            }
        }
        // Native search input supplies browser semantics; surrounding layout uses Compose wrappers.
        Input(InputType.Search, attrs = { classes("player-search"); placeholder("Search for a player"); value(search); attr("aria-label", "Search players"); onInput { search = it.value } })
        Column(Modifier.attrsModifier { classes("player-list") }) {
            Button(onClick = { onPlayer(null) }, modifier = Modifier.attrsModifier { classes("player-option"); if (player == null) classes("selected") }) {
                Box(Modifier.attrsModifier { classes("avatar") }) { FaUsers() }; SpanText("Everyone"); if (player == null) FaCheck()
            }
            players.filter { it.name.contains(search, ignoreCase = true) }.forEach { p ->
                Button(onClick = { onPlayer(p.id) }, modifier = Modifier.attrsModifier { classes("player-option"); if (player == p.id) classes("selected") }) {
                    PlayerAvatar(p); SpanText(p.name); if (player == p.id) FaCheck()
                }
            }
        }
        Button(onClick = { onClose() }, modifier = Modifier.attrsModifier { classes("apply-filter") }) { SpanText("Show highlights"); FaArrowRight() }
        SpanText("Player filters show matches they took part in.", Modifier.attrsModifier { classes("panel-note") })
    }
}
