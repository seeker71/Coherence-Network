package com.coherence.sema.sense

// Players: what the music players of this phone say they play. Android tells it to an app that its person lets hear
// notifications, and to no other. This one listens to none of them: it only asks the players.

import android.app.NotificationManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaMetadata
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.SystemClock
import android.service.notification.NotificationListenerService

class Players : NotificationListenerService() {
    companion object {
        private fun me(ctx: Context) = ComponentName(ctx, Players::class.java)
        fun allowed(ctx: Context): Boolean = ctx.getSystemService(NotificationManager::class.java).isNotificationListenerAccessGranted(me(ctx))
        fun ask(): Intent = Intent(android.provider.Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)

        // A film, a game and someone reading a book aloud say so, and are no music.
        private fun music(ctx: Context): Boolean = ctx.getSystemService(AudioManager::class.java).activePlaybackConfigurations.map { it.audioAttributes }
            .any { it.usage in setOf(AudioAttributes.USAGE_MEDIA, AudioAttributes.USAGE_UNKNOWN) && it.contentType !in setOf(AudioAttributes.CONTENT_TYPE_SPEECH, AudioAttributes.CONTENT_TYPE_MOVIE) }

        fun now(ctx: Context): Playing? = try {
            if (!allowed(ctx) || !music(ctx)) null
            else ctx.getSystemService(MediaSessionManager::class.java).getActiveSessions(me(ctx)).firstNotNullOfOrNull { player ->
                val state = player.playbackState?.takeIf { it.state == PlaybackState.STATE_PLAYING }; val of = player.metadata
                if (state == null || of == null) null else playing(
                    of.getString(MediaMetadata.METADATA_KEY_TITLE), of.getString(MediaMetadata.METADATA_KEY_ARTIST) ?: of.getString(MediaMetadata.METADATA_KEY_ALBUM_ARTIST),
                    state.position, SystemClock.elapsedRealtime() - state.lastPositionUpdateTime, state.playbackSpeed, of.getLong(MediaMetadata.METADATA_KEY_DURATION))
            }
        } catch (e: SecurityException) { null }

        // A player says where it was at some moment, and how fast it goes since.
        fun playing(title: String?, artist: String?, position: Long, since: Long, speed: Float, long: Long): Playing? =
            if (title.isNullOrBlank()) null else Playing(title.trim(), artist.orEmpty().trim(), (position + since * speed.toDouble()).coerceAtLeast(0.0) / 1000, long.coerceAtLeast(0) / 1000.0)
    }
}
