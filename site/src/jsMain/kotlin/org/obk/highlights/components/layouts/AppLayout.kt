package org.obk.highlights.components.layouts

import androidx.compose.runtime.Composable
import com.varabyte.kobweb.compose.foundation.layout.*
import com.varabyte.kobweb.compose.ui.Modifier
import com.varabyte.kobweb.compose.ui.Alignment
import com.varabyte.kobweb.compose.ui.attrsModifier
import com.varabyte.kobweb.silk.components.forms.Button
import com.varabyte.kobweb.silk.components.icons.fa.*
import com.varabyte.kobweb.silk.components.text.SpanText

@Composable
fun AppLayout(playerLabel: String, filterActive: Boolean, musicOn: Boolean, onFilter: () -> Unit,
              onMusic: () -> Unit, onHome: () -> Unit, content: @Composable () -> Unit) {
    Column(Modifier.attrsModifier { classes("app") }) {
        Row(Modifier.attrsModifier { classes("app-header") }) {
            Button(onClick = { onHome() }, modifier = Modifier.attrsModifier { classes("brand"); attr("aria-label", "OBK Highlights home") }) {
                Box(Modifier.attrsModifier { classes("brand-mark") }, contentAlignment = Alignment.Center) { SpanText("8") }
                Column { SpanText("OBK", Modifier.attrsModifier { classes("brand-club") }); SpanText("HIGHLIGHTS", Modifier.attrsModifier { classes("brand-title") }) }
            }
            Row(Modifier.attrsModifier { classes("header-controls") }) {
                Button(onClick = { onMusic() }, modifier = Modifier.attrsModifier {
                    classes("icon-button"); attr("aria-label", if (musicOn) "Mute music" else "Play music")
                    attr("aria-pressed", musicOn.toString()); attr("title", if (musicOn) "Music on" else "Music off")
                }) { if (musicOn) FaVolumeHigh() else FaVolumeXmark() }
                Button(onClick = { onFilter() }, modifier = Modifier.attrsModifier {
                    classes("filter-button"); if (filterActive) classes("selected")
                    attr("aria-label", "Filter highlights by player, tournament and shot type")
                }) { FaSliders(); SpanText(playerLabel) }
            }
        }
        content()
    }
}
