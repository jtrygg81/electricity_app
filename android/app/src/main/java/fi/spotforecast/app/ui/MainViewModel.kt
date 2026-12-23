package fi.spotforecast.app.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import fi.spotforecast.app.data.AppSettings
import fi.spotforecast.app.data.Repository
import fi.spotforecast.app.data.UiData
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

class MainViewModel(app: Application) : AndroidViewModel(app) {
    val repo = Repository.get(app)
    val data: StateFlow<UiData> = repo.state
    val settings: StateFlow<AppSettings> = repo.settings.flow.stateIn(viewModelScope, SharingStarted.Eagerly, AppSettings())

    fun refresh() { viewModelScope.launch { repo.refresh() } }
    fun save(s: AppSettings) { viewModelScope.launch { repo.settings.update(s); repo.refresh() } }
    fun diagnostics(): List<String> = repo.diag.tail()
}
