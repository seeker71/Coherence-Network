package com.coherence.sema.mesh

// Meeting: what two bodies say to each other on a line. Both greet. "world|give" asks for all the other holds,
// which comes as facts and ends with "world|end"; facts that are told end the same way. "sound|span" asks to
// measure how far the two are apart (SoundSpan). "eye|give" asks for the last still of each lens, so that a body
// with a better recognizer can look too: "eye|lens|when|direction|place|bytes|focal,right,down,ahead", the picture, and at
// last "eye|end"; "eye|now" takes new ones first. The last numbers tell two eyes how they stand to each other (Still).
// "sound|ear" does the same but gives what was heard, "heard|bytes" and the recording, for the other to look through.
// "sound|apart|body|metres" tells what was just measured, which places the body in the room during a walk (SpaceScan).
// "space|give" asks for the model of the room: "space|bytes" and the model.
// "tunes|list" asks which pieces of music a body knows: "tune|id|marks|named", and at last "tunes|end". "tune|give|id"
// asks for one, which comes as its lines (sense/Tunes.kt); a body gives one to the other in the same lines.
// "words|live" stays on the line: each sentence comes as a fact as soon as it is heard (sense/Talk.kt), and "words|here"
// every two seconds without one, until the other leaves.

import com.coherence.sema.sense.CameraEye
import com.coherence.sema.sense.SpaceScan
import com.coherence.sema.sense.Talk
import com.coherence.sema.sense.Tunes
import java.net.Socket

object Meeting {
    private const val MOST_LINES = 20_000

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
        val told = ArrayList<Fact>(); val tune = ArrayList<String>()
        repeat(MOST_LINES) {
            val line = hear() ?: return
            when {
                line == "world|give" -> { World.now().forEach { say(it.line()) }; say("world|end") }
                line == "world|end" -> { World.take(organ, told); told.clear(); say("world|taken") }
                line == "eye|give" || line == "eye|now" -> {
                    if (line == "eye|now") World.look?.invoke()
                    for (still in CameraEye.stills()) {
                        val picture = try { still.file.readBytes() } catch (e: java.io.IOException) { continue }
                        say("eye|${if (still.front) "front" else "back"}|${still.at / 1000}|${still.looks?.toInt() ?: ""}|${World.clean(still.place)}|${picture.size}|${still.lens()}")
                        out.write(picture); out.flush()
                    }
                    say("eye|end")
                }
                line == "sound|ear" -> {
                    val lent = World.lendEar?.invoke {
                        SpaceScan.spanBegins()
                        val (heard, why) = SoundSpan.listen { say("sound|listening") }
                        SpaceScan.spanEnds()
                        if (heard == null) say("sound|$why") else { val b = SoundSpan.bytes(heard); say("heard|${b.size}"); out.write(b); out.flush() }
                    } ?: false
                    if (!lent) say("sound|the ear is not free")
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
                line == "words|live" -> {
                    var n = Talk.last
                    try {
                        while (true) {
                            val new = Talk.after(n, 2_000)
                            if (new.isEmpty()) say("words|here")
                            for (one in new) { say(Talk.fact(organ, one).line()); n = one.n }
                        }
                    } catch (e: java.io.IOException) { return }      // it has left
                }
                line == "tunes|list" -> { Tunes.known.value.forEach { say("tune|${it.id}|${it.marks.size}|${if (it.named) 1 else 0}") }; say("tunes|end") }
                line.startsWith("tune|give|") -> Tunes.known.value.firstOrNull { it.id == line.substring(10) }?.lines()?.forEach(::say) ?: say("tune|end")
                line == "tune|end" -> { say(if (Tunes.read(tune)?.let(Tunes::take) == true) "tune|taken" else "tune|known"); tune.clear() }
                line.startsWith("tune|") -> { tune.clear(); tune.add(line) }
                line.startsWith("marks|") -> if (tune.size < 500) tune.add(line)
                line.startsWith("fact|") -> World.fact(line)?.let { told.add(it) }
                else -> World.take(organ, World.greeted(line) ?: return)
            }
        }
    }
}
