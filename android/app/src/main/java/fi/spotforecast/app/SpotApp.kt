package fi.spotforecast.app

import android.app.Application
import fi.spotforecast.app.data.Repository
import fi.spotforecast.app.work.UpdateWorker
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

class SpotApp : Application() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    override fun onCreate() {
        super.onCreate()
        val repo = Repository.get(this)
        scope.launch {
            repo.settings.flow.map { it.autoUpdate }.distinctUntilChanged().collect { UpdateWorker.schedule(this@SpotApp, it) }
        }
    }
}
