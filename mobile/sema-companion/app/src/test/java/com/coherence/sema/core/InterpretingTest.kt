package com.coherence.sema.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.DataInputStream
import java.io.EOFException
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder

class InterpretingTest {
    private val tree = File("build/nums/assets/nums/interpret")

    @Test fun knowsTheWeightsTheSeedNames() {
        val weights = Interpreting.weights(File(tree, "weights").readText())!!
        assertEquals("Hy-MT3-1.8B-Q4_K_M", weights.name); assertEquals("bae6e591", weights.digest.take(8))
        for (other in listOf("", "a", "../a ${"0".repeat(64)}", "a ${"0".repeat(63)}", "fault [#2 6b696e64]")) assertNull(other, Interpreting.weights(other))
    }

    @Test fun asksWithThreeShortTextsAndTheText() {
        val all = Interpreting.asked("/w", "en", "de", "Grüß")!!
        assertEquals(Interpreting.RECORD, all.size)
        assertArrayEquals(byteArrayOf(2) + "/w".toByteArray() + byteArrayOf(2) + "en".toByteArray() + byteArrayOf(2) + "de".toByteArray() + byteArrayOf(0), all.copyOf(10))
        assertArrayEquals(byteArrayOf(6, 0, 0, 0) + "Grüß".toByteArray() + byteArrayOf(0), all.copyOfRange(512, 523))
        assertNull(Interpreting.asked("/w", "en", "de", "")); assertNull(Interpreting.asked("/w", "en", "de", "a".repeat(1501)))
        assertEquals(4096, Interpreting.asked("/w", "en", "de", "a".repeat(1500))!!.size)
    }

    private fun from(vararg bytes: ByteArray) = DataInputStream(ByteArrayInputStream(bytes.fold(ByteArray(0)) { a, b -> a + b }))
    private fun head(size: Int, millis: Int, tokens: Int) = "SAID".toByteArray() + ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN).putInt(size).putInt(millis).putInt(tokens).array()

    @Test fun readsOneAnswerAfterAnother() {
        val said = from(head(4, 1464, 3), "Oui.".toByteArray(), head(6, 2249, 10), "今晚".toByteArray())
        assertEquals(Interpreting.Said("Oui.", 1464, 3) to "", Interpreting.read(said))
        assertEquals("今晚", Interpreting.read(said).first!!.text)
        assertNull(Interpreting.read(said).first)
    }

    @Test fun saysWhyThereIsNoAnswer() {
        assertEquals(null to "said fault [#2 6b696e64]", Interpreting.read(from("fault [#2 6b696e64]\n".toByteArray())))
        assertEquals("an answer of 24001 bytes", Interpreting.read(from(head(24_001, 1, 1))).second)
        assertEquals("the answer broke off", try { Interpreting.read(from(head(9, 1, 1), "Oui".toByteArray())); "" } catch (e: EOFException) { e.message })
    }

    @Test fun goesOnWhereTheFetchStopped() {
        assertEquals(true, Interpreting.goesOn(206, 5)); assertEquals(false, Interpreting.goesOn(200, 5)); assertEquals(false, Interpreting.goesOn(200, 0))
        for (answer in listOf(404, 416, 500, 302)) assertNull(Interpreting.goesOn(answer, 5))
    }

    // A server of its own sends the whole, or the rest when it is asked for the rest, and first sends elsewhere, as Hugging Face does.
    @Test fun theRestIsAddedToWhatHasCome() {
        val all = ByteArray(700_000) { (it * 31 / 7).toByte() }; val asked = java.util.Collections.synchronizedList(mutableListOf<String?>())
        val server = java.net.ServerSocket(0, 9, java.net.InetAddress.getByName("127.0.0.1")); val at = "http://127.0.0.1:${server.localPort}"
        Thread { try { while (true) server.accept().use { one ->
            val lines = generateSequence(one.getInputStream().bufferedReader()::readLine).takeWhile { it.isNotEmpty() }.toList(); val to = one.getOutputStream()
            fun head(what: String) = to.write("HTTP/1.1 $what\r\nConnection: close\r\n\r\n".toByteArray())
            when (lines[0].split(" ")[1]) {
                "/there" -> head("302 Found\r\nLocation: $at/file\r\nContent-Length: 0")
                "/file" -> {
                    val range = lines.firstOrNull { it.startsWith("Range: ") }?.removePrefix("Range: "); asked += range; val from = range?.removePrefix("bytes=")?.removeSuffix("-")?.toInt() ?: 0
                    head("${if (from > 0) "206 Partial Content" else "200 OK"}\r\nContent-Length: ${all.size - from}"); to.write(all, from, all.size - from)
                }
                else -> head("404 Not Found\r\nContent-Length: 0")
            }
            to.flush()
        } } catch (_: java.net.SocketException) { } }.apply { isDaemon = true }.start()
        val part = File.createTempFile("weights", ".part")
        try {
            Interpreting.come("$at/there", part); assertArrayEquals(all, part.readBytes())
            part.writeBytes(all.copyOf(300_001)); Interpreting.come("$at/there", part); assertArrayEquals(all, part.readBytes())
            assertEquals(listOf(null, "bytes=300001-"), asked)
            part.writeBytes(all.copyOf(9)); assertEquals("the address answered 404", try { Interpreting.come("$at/none", part); "" } catch (e: java.io.IOException) { e.message })
            assertEquals(9, part.length())
        } finally { server.close(); part.delete() }
    }

    @Test fun leavesMemoryToTheOthers() {
        assertTrue(Interpreting.room(3_900_000_000, 400_000_000)); assertFalse(Interpreting.room(2_000_000_000, 400_000_000))
    }

    @Test fun namesALanguageAsTheModelDoes() {
        assertEquals(listOf("en", "zh", "zh-TR", "ar", "id", "pt"), listOf("en-US", "zh-Hans", "zh-Hant", "ar-EG", "in", "pt").map(Interpreting::code))
    }

    // What the program reads on the phone travels with the app.
    @Test fun theKernelsAndThePlanCameAlong() {
        val here = tree.listFiles()!!
        assertEquals(16, here.count { it.extension == "spv" })
        for (kernel in here.filter { it.extension == "spv" }) assertArrayEquals(kernel.name, byteArrayOf(3, 2, 0x23, 7), kernel.readBytes().copyOf(4))
        assertEquals("CKNODES", String(File(tree, "stages.ck").readBytes().copyOf(7)))
        for (name in listOf("plan", "tokens", "speak", "languages")) assertTrue(name, File(tree, "$name.ck").exists())
        assertEquals(File("../nums/interpret/made-of").readText().trim(), Hearing.digest(File("../nums/interpret/interpret.comp").inputStream()))
    }
}
