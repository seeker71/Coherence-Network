package com.coherence.sema.mesh

// Meeting: what two bodies say to each other on a line. Both greet. "world|give" asks for all the other holds,
// which comes as facts and ends with "world|end"; facts that are told end the same way. "sound|span" asks to
// measure how far the two are apart (SoundSpan).

import java.net.Socket

object Meeting {
    private const val MOST_LINES = 400

    fun hold(peer: Socket, organ: String, version: Int) {
        val out = peer.getOutputStream(); val from = peer.getInputStream().bufferedReader()
        fun say(line: String) { out.write("$line\n".toByteArray()); out.flush() }
        fun hear(): String? {
            val held = StringBuilder()
            while (held.length < 2_000) { val c = from.read(); if (c < 0) return null; if (c == '\n'.code) return held.toString(); held.append(c.toChar()) }
            return null
        }
        peer.soTimeout = 3_000
        say(World.greeting(organ, version))
        val told = ArrayList<Fact>()
        repeat(MOST_LINES) {
            val line = hear() ?: return
            when {
                line == "world|give" -> { World.now().forEach { say(it.line()) }; say("world|end") }
                line == "world|end" -> { World.take(organ, told); told.clear(); say("world|taken") }
                line == "sound|span" -> {
                    val lent = World.lendEar?.invoke { say("sound|" + SoundSpan.count { say("sound|listening") }) } ?: false
                    if (!lent) say("sound|the ear is not free")
                }
                line.startsWith("fact|") -> World.fact(line)?.let { told.add(it) }
                else -> World.take(organ, World.greeted(line) ?: return)
            }
        }
    }
}
