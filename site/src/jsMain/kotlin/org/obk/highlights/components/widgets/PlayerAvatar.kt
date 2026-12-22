package org.obk.highlights.components.widgets

import androidx.compose.runtime.*
import com.varabyte.kobweb.compose.foundation.layout.Box
import com.varabyte.kobweb.compose.ui.Alignment
import com.varabyte.kobweb.compose.ui.Modifier
import com.varabyte.kobweb.compose.ui.attrsModifier
import com.varabyte.kobweb.silk.components.graphics.Image
import com.varabyte.kobweb.silk.components.icons.fa.FaUser
import org.obk.highlights.model.Player

@Composable
fun PlayerAvatar(player: Player, large: Boolean = false) {
    var failed by remember(player.imageUrl) { mutableStateOf(false) }
    Box(Modifier.attrsModifier { classes("avatar"); if (large) classes("avatar-large") }, contentAlignment = Alignment.Center) {
        if (player.imageUrl != null && !failed) {
            Image(player.imageUrl, player.name, Modifier.attrsModifier {
                attr("loading", "lazy"); attr("referrerpolicy", "no-referrer")
                addEventListener("error") { failed = true }
            })
        } else FaUser()
    }
}
