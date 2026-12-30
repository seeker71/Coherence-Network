package com.coherence.sema.data

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File
import java.net.ServerSocket
import kotlin.concurrent.thread

// Doors of every kind on this machine, looked at as the phone looks at the real ones.
class DoorsTest {
    private val server = ServerSocket(0)
    private val at = "http://127.0.0.1:${server.localPort}"
    @Volatile private var healed = false

    init {
        thread(isDaemon = true) {
            while (!server.isClosed) try { val s = server.accept(); thread(isDaemon = true) { s.use {
                val path = it.getInputStream().bufferedReader().readLine()?.split(" ")?.getOrNull(1) ?: return@use
                if (path == "/slow") Thread.sleep(3_000)
                val (code, body) = when (path) {
                    "/gone" -> 404 to "gone"
                    "/error" -> 200 to "<h1>Belanja</h1><h2>Something went wrong</h2>"
                    "/once" -> if (healed) 200 to "Belanja" else { healed = true; 502 to "" }
                    "/empty" -> 200 to "<h1></h1>"
                    else -> 200 to "<h1>Belanja</h1><script>\"Something went wrong\"</script>"
                }
                it.getOutputStream().write("HTTP/1.1 $code x\r\nContent-Length: ${body.length}\r\nConnection: close\r\n\r\n$body".toByteArray())
            } } } catch (e: Exception) { }
        }
    }

    @After fun close() = server.close()

    private fun list(vararg doors: Pair<String, String>) =
        DoorList(doors.map { Door(it.first, it.second, listOf("Belanja")) }, listOf(">Something went wrong"))
    private fun walk(elsewhere: String = "$at/fine") = DoorWalk(elsewhere, timeoutMs = 1_500, pauseMs = 10, slowMs = 1_000)

    @Test fun everyKindOfDoor() {
        val seen = walk().walk(list("Fine" to "$at/fine", "Gone" to "$at/gone", "Error" to "$at/error", "Empty" to "$at/empty",
            "Slow" to "$at/slow", "Once" to "$at/once", "Nowhere" to "http://nothing.invalid/"))
        assertEquals("doors 2/7 open; closed: Gone (answered 404), Error (shows an error), " +
            "Empty (lacks what people come for), Slow (no answer), Nowhere (no answer)", seen.said())
    }

    @Test fun openDoors() = assertEquals("doors 1/1 open", walk().walk(list("Fine" to "$at/fine")).said())

    @Test fun aDeviceThatCannotSeeOutClaimsNothing() {
        listOf("http://nothing.invalid/", "$at/slow", "$at/gone").forEach {
            assertEquals("doors unseen", walk(it).walk(list("Gone" to "$at/gone")).said())
        }
    }

    @Test fun theListInTheRepository() {
        val list = DoorList.read(File("../../../config/doors.json").readText())
        assertNotNull(list)
        assertEquals(list!!.doors.size, list.doors.map { it.name }.toSet().size)
        assertNull(DoorList.read("{\"doors\": []}"))
        assertNull(DoorList.read("<html>"))
    }
}
