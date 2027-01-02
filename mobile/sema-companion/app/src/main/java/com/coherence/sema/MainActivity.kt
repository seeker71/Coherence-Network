package com.coherence.sema

import android.Manifest
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.lifecycle.lifecycleScope
import com.coherence.sema.ui.SemaApp
import com.coherence.sema.ui.theme.SemaTheme
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {

    private val state: AppState by viewModels()

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
            // Whatever was granted, sense with it; whatever wasn't stays an honest "unread".
            Body.shown(true)
            com.coherence.sema.service.PresenceService.start(this)
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            SemaTheme { SemaApp(state) }
        }
        state.heartbeatLoop()
        lifecycleScope.launch {      // a walk through the room is watched, not touched
            com.coherence.sema.sense.SpaceScan.going.collect {
                if (it.on) window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) else window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }
        // Arm the sovereignty beat: from this install on, the phone reconnects,
        // senses, contributes, and checks for its own updates with no tending.
        com.coherence.sema.service.SovereignWorker.schedule(this)
        // Always-on presence (started in onResume): never off the mesh while there's any network — re-announces the
        // instant wifi/cellular/hotspot becomes available, and (via PresencePulse) an allow-
        // while-idle alarm carries the beat through the deep, stationary night a foreground
        // service alone cannot. Ask once for the battery-optimization whitelist — the standing
        // Doze network exemption that keeps "Urs's S23 Ultra" listed while it sleeps.
        com.coherence.sema.service.PresencePulse.ensureExemptFromDoze(this)
        requestSenses()
    }

    private fun requestSenses() {
        val wanted = mutableListOf(
            Manifest.permission.RECORD_AUDIO,
            Manifest.permission.CAMERA,
            Manifest.permission.ACCESS_FINE_LOCATION,
        )
        if (Build.VERSION.SDK_INT >= 33) {
            wanted += Manifest.permission.POST_NOTIFICATIONS
        }
        permissionLauncher.launch(wanted.toTypedArray())
    }

    // On screen, and so also right after the permission questions, the service may have the camera:
    // each return gives it back where a start in the background had to do without.
    override fun onResume() {
        super.onResume()
        com.coherence.sema.service.PresenceService.start(this)
        com.coherence.sema.sense.SpaceScan.screen = java.lang.ref.WeakReference(this)
    }

    override fun onPause() {
        com.coherence.sema.sense.SpaceScan.stop()      // the camera is only ours while the app is on screen
        super.onPause()
    }

    // The body senses on without a screen, as far as Android lends the service its senses (Body).
    override fun onStart() { super.onStart(); Body.shown(true) }
    override fun onStop() { Body.shown(false); super.onStop() }
}
