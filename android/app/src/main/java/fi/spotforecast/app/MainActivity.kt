package fi.spotforecast.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import fi.spotforecast.app.ui.MainViewModel
import fi.spotforecast.app.ui.screens.ChartScreen
import fi.spotforecast.app.ui.screens.ExplainScreen
import fi.spotforecast.app.ui.screens.HomeScreen
import fi.spotforecast.app.ui.screens.PerformanceScreen
import fi.spotforecast.app.ui.screens.SettingsScreen
import fi.spotforecast.app.ui.theme.SpotTheme

private data class Tab(val title: String, val icon: ImageVector)
private val TABS = listOf(Tab("Etusivu", Icons.Filled.Home), Tab("Kaavio", Icons.Filled.DateRange),
    Tab("Selitys", Icons.Filled.Info), Tab("Tarkkuus", Icons.Filled.Star), Tab("Asetukset", Icons.Filled.Settings))

class MainActivity : ComponentActivity() {
    private val vm: MainViewModel by viewModels()

    @OptIn(ExperimentalMaterial3Api::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            SpotTheme {
                val data by vm.data.collectAsStateWithLifecycle()
                val settings by vm.settings.collectAsStateWithLifecycle()
                var tab by rememberSaveable { mutableIntStateOf(0) }
                Scaffold(
                    topBar = { TopAppBar(title = { Text("Pörssisähköennuste – ${TABS[tab].title}") }) },
                    bottomBar = {
                        NavigationBar {
                            TABS.forEachIndexed { i, t ->
                                NavigationBarItem(selected = tab == i, onClick = { tab = i },
                                    icon = { Icon(t.icon, contentDescription = t.title) }, label = { Text(t.title) })
                            }
                        }
                    }
                ) { pad ->
                    Box(Modifier.padding(pad)) {
                        when (tab) {
                            0 -> HomeScreen(data, settings, vm::refresh)
                            1 -> ChartScreen(data, settings)
                            2 -> ExplainScreen(data, settings)
                            3 -> PerformanceScreen(data)
                            else -> SettingsScreen(settings, data, vm::diagnostics, vm::save)
                        }
                    }
                }
            }
        }
    }

    override fun onResume() { super.onResume(); vm.refresh() }
}
