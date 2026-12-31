package com.coherence.sema.mesh

// LanMdnsTransport — the first stack wired to a real second transport (rank 7). No radio
// built: this is Android's own NsdManager (mDNS/DNS-SD) + a plain TCP ServerSocket. The
// phone advertises `_sema-mesh._tcp`, and any organ on the same network discovers it and
// reads a presence frame — the mesh reaching a peer directly, no cloud proxy in the path.
//
// Provable from any Mac on the same wifi:
//   dns-sd -B _sema-mesh._tcp                       # the phone appears
//   dns-sd -L "sema-<id>" _sema-mesh._tcp           # its host + port
//   nc <phone-ip> <port>                            # reads: sema-mesh|<organ>|<v>|<name>=<value>|…
//
// Both speak: the frame carries what the phone senses now (Near), the other answers with a frame of
// its own, and with "sound|span" the two measure how far they are apart (SoundSpan).

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import com.coherence.sema.core.DeviceIdentity
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread

class LanMdnsTransport(
    private val context: Context,
    private val versionCode: Int,
) : MeshTransport {

    override val id = "lan-mdns"
    override val rank = 7

    private val serviceType = "_sema-mesh._tcp"
    private var server: ServerSocket? = null
    private var nsd: NsdManager? = null
    private var regListener: NsdManager.RegistrationListener? = null
    private var accept: Thread? = null
    @Volatile private var advertising = false

    override fun start() {
        if (server != null) return
        val organ = DeviceIdentity.organId(context)
        val sock = try { ServerSocket(0) } catch (e: Exception) { return }  // ephemeral port
        server = sock

        accept = thread(name = "sema-lan-mesh", isDaemon = true) {
            while (!sock.isClosed) {
                try {
                    val peer = sock.accept()
                    thread(name = "sema-lan-peer", isDaemon = true) { runCatching { peer.use { meet(it, organ) } } }
                } catch (e: Exception) { if (sock.isClosed) break }
            }
        }

        val info = NsdServiceInfo().apply {
            serviceName = "sema-$organ"
            this.serviceType = this@LanMdnsTransport.serviceType
            port = sock.localPort
        }
        val mgr = context.getSystemService(Context.NSD_SERVICE) as NsdManager
        nsd = mgr
        regListener = object : NsdManager.RegistrationListener {
            override fun onServiceRegistered(s: NsdServiceInfo) { advertising = true }
            override fun onRegistrationFailed(s: NsdServiceInfo, err: Int) { advertising = false }
            override fun onServiceUnregistered(s: NsdServiceInfo) { advertising = false }
            override fun onUnregistrationFailed(s: NsdServiceInfo, err: Int) {}
        }
        try {
            mgr.registerService(info, NsdManager.PROTOCOL_DNS_SD, regListener)
        } catch (e: Exception) { advertising = false }
    }

    // One meeting: the phone says what it senses, then hears what the other says, for as long as it goes on.
    private fun meet(peer: Socket, organ: String) {
        val out = peer.getOutputStream()
        fun say(line: String) { out.write("$line\n".toByteArray()); out.flush() }
        say(Near.frame(organ, versionCode))
        peer.soTimeout = 3_000
        val from = peer.getInputStream().bufferedReader()
        repeat(4) {
            val line = CharArray(2_000).let { held ->
                var n = 0
                while (n < held.size) { val c = from.read(); if (c < 0) return; if (c == '\n'.code) break; held[n++] = c.toChar() }
                String(held, 0, n)
            }
            if (line == "sound|span") {
                val lent = Near.lendEar?.invoke { say("sound|" + SoundSpan.count { say("sound|listening") }) } ?: false
                if (!lent) say("sound|the ear is not free")
            } else if (!Near.heard(line)) return
        }
    }

    override fun stop() {
        try { regListener?.let { nsd?.unregisterService(it) } } catch (e: Exception) {}
        try { server?.close() } catch (e: Exception) {}
        server = null; advertising = false
    }

    override fun reachable(): Boolean = advertising && server?.isClosed == false
}
