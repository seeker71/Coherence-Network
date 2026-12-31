package com.coherence.sema.mesh

// Meeting: what two bodies say to each other on a line. Both greet. "world|give" asks for all the other holds,
// which comes as facts and ends with "world|end"; facts that are told end the same way. "sound|span" asks to
// measure how far the two are apart (SoundSpan). "eye|give" asks for the last still of each lens, so that a body
// with a better recognizer can look too: "eye|lens|when|direction|place|bytes", the picture, and at last "eye|end".
// "sound|apart|body|metres" tells what was just measured, which places the body in the room during a walk (SpaceScan).
// "space|give" asks for the model of the room: "space|bytes" and the model.

import com.coherence.sema.sense.CameraEye
import com.coherence.sema.sense.SpaceScan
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
                line == "eye|give" -> {
                    for (still in CameraEye.stills()) {
                        val picture = try { still.file.readBytes() } catch (e: java.io.IOException) { continue }
                        say("eye|${if (still.front) "front" else "back"}|${still.at / 1000}|${still.looks?.toInt() ?: ""}|${World.clean(still.place)}|${picture.size}")
                        out.write(picture); out.flush()
                    }
                    say("eye|end")
                }
                line == "sound|span" -> {
                    val lent = World.lendEar?.invoke {
                        SpaceScan.spanBegins()
                        val counted = SoundSpan.count { say("sound|listening") }
                        SpaceScan.spanEnds(); say("sound|$counted")
                    } ?: false
                    if (!lent) say("sound|the ear is not free")
                }
                line.startsWith("sound|apart|") -> line.split("|").let { said -> said.getOrNull(3)?.toFloatOrNull()?.let { SpaceScan.apart(said[2], it) } }
                line == "space|give" -> {
                    val space = SpaceScan.space.value?.bytes() ?: ByteArray(0)
                    say("space|${space.size}"); out.write(space); out.flush()
                }
                line.startsWith("fact|") -> World.fact(line)?.let { told.add(it) }
                else -> World.take(organ, World.greeted(line) ?: return)
            }
        }
    }
}
