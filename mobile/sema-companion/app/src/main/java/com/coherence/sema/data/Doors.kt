package com.coherence.sema.data

// Is the hosted service there for the people who use it? Each public door is opened the way a
// visitor does, and is open when it holds what people come for. The list is config/doors.json of
// the repository, the same one NUMS on the server and the Mac read; the words that go on the mesh
// have one shape for all of them. Plain JVM code: nothing of Android is needed to judge a door.

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

data class Door(val name: String, val url: String, val holds: List<String>)

data class DoorList(val doors: List<Door>, val broken: List<String>) {
    companion object {
        fun read(json: String): DoorList? = try {
            val root = JSONObject(json)
            val rows = root.getJSONArray("doors")
            val doors = (0 until rows.length()).map { i ->
                val row = rows.getJSONObject(i)
                Door(row.getString("name"), row.getString("url"), texts(row.getJSONArray("holds")))
            }
            if (doors.isEmpty()) null else DoorList(doors, texts(root.getJSONArray("broken")))
        } catch (e: Exception) { null }

        private fun texts(a: JSONArray) = (0 until a.length()).map { a.getString(it) }
    }
}

// What was seen: the reason each closed door gave, or `unseen` when this device could not look.
data class DoorReading(val of: Int, val closed: Map<String, String>, val unseen: Boolean = false) {
    fun said(): String = when {
        unseen -> "doors unseen"
        closed.isEmpty() -> "doors $of/$of open"
        else -> "doors ${of - closed.size}/$of open; closed: " +
            closed.entries.joinToString(", ") { "${it.key} (${it.value})" }
    }
}

class DoorWalk(
    private val elsewhere: String = "https://www.google.com/generate_204",
    private val timeoutMs: Int = 12_000,
    private val pauseMs: Long = 8_000,
    private val slowMs: Long = 5_000,
) {
    fun walk(list: DoorList): DoorReading {
        val first = open(list.doors, list.broken)
        if (first.isEmpty()) return DoorReading(list.doors.size, emptyMap())
        Thread.sleep(pauseMs)
        // Closed only when it is closed twice, and never on the word of a device whose own way out
        // is shut or slow: a page that has nothing to do with us tells which side it is.
        val again = open(list.doors.filter { it.name in first }, list.broken)
        if (again.isNotEmpty() && !seesOut()) return DoorReading(list.doors.size, emptyMap(), unseen = true)
        return DoorReading(list.doors.size, again)
    }

    private fun open(doors: List<Door>, broken: List<String>): Map<String, String> {
        val pool = Executors.newFixedThreadPool(doors.size)
        try {
            val asked = doors.map { door -> pool.submit(Callable { why(door, broken) }) }
            val closed = LinkedHashMap<String, String>()
            doors.zip(asked).forEach { (door, answer) ->
                val why = try { answer.get(timeoutMs * 2L, TimeUnit.MILLISECONDS) } catch (e: Exception) { "no answer" }
                if (why != null) closed[door.name] = why
            }
            return closed
        } finally { pool.shutdownNow() }
    }

    private fun why(door: Door, broken: List<String>): String? {
        val c = try { connect(door.url) } catch (e: Exception) { return "no answer" }
        return try {
            val code = c.responseCode
            if (code != 200) return "answered $code"
            val body = c.inputStream.bufferedReader().use { it.readText() }
            when {
                broken.any { it in body } -> "shows an error"
                door.holds.any { it !in body } -> "lacks what people come for"
                else -> null
            }
        } catch (e: Exception) { "no answer" } finally { c.disconnect() }
    }

    private fun seesOut(): Boolean {
        val from = System.nanoTime()
        val c = try { connect(elsewhere) } catch (e: Exception) { return false }
        return try {
            c.responseCode in 200..299 && (System.nanoTime() - from) / 1_000_000 < slowMs
        } catch (e: Exception) { false } finally { c.disconnect() }
    }

    private fun connect(url: String) = (URL(url).openConnection() as HttpURLConnection).apply {
        connectTimeout = timeoutMs
        readTimeout = timeoutMs
        useCaches = false
    }
}
