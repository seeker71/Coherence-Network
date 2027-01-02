package com.coherence.sema

import android.app.Application
import com.coherence.sema.core.CrashNote

class SemaApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        CrashNote.keep(this)
        Body.begin(this)
    }
}
