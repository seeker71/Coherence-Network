package com.coherence.sema.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

// Against the programs themselves: the proofs that nums/build.sh asked NUMS, as they stand in the app.
class RoomTest {
    private val nums = File("build/nums/assets/nums")
    private val proofs = Pocket.proofs(File(nums, "proofs").readText()).filter { it.first.startsWith("rooms/") }
    private fun first(program: String) = Room.rooms(proofs.first { it.first == "rooms/$program.ck" }.third)!!
    private fun all(parts: List<Part>): List<Part> = parts.flatMap { listOf(it) + all(it.parts) }

    @Test fun everyRoomIsReadInEveryAnswer() {
        assertEquals(setOf("circle", "frame", "memory", "news", "presence", "recognize", "self", "sema", "senses", "space", "transcript", "world"),
            proofs.map { it.first.removePrefix("rooms/").removeSuffix(".ck") }.toSet())
        for ((program, _, said) in proofs) assertTrue(program, Room.rooms(said)!!.values.all { it.isNotEmpty() })
    }

    @Test fun theFrameHasADoorToEachRoom() {
        val doors = first("frame").getValue("doors")
        assertEquals(listOf("presence", "news", "sema", "circle", "memory", "senses", "self"), doors.map { it.words[0] })
        for (door in doors) assertTrue(door.words[0], door.words[0] in first(door.words[0]))
        for (opened in proofs.flatMap { all(Room.rooms(it.third)!!.values.flatten()) }.filter { it.kind == "do" && it.words[0] == "open" })
            assertTrue(opened.words[1], opened.words[1] in first(opened.words[1]))
    }

    // A kind, a thing to do or a name that the app does not know would show as a hole on the phone.
    @Test fun theProgramsSayOnlyWhatTheAppKnows() {
        fun source(name: String) = File("src/main/java/com/coherence/sema/$name").readText()
        val view = source("ui/RoomView.kt") + source("core/Room.kt") + source("ui/SemaApp.kt"); val rooms = source("Rooms.kt") + source("core/Self.kt")
        // What a `from` brings, and what our API names there.
        val brought = mapOf("news" to listOf("title", "description", "url", "source", "published_at", "published_at-day"))
        val from = proofs.flatMap { all(Room.rooms(it.third)!!.values.flatten()) }.filter { it.kind == "from" }.map { it.words[0] }.toSet()
        assertEquals(brought.keys, from)
        for (part in proofs.flatMap { all(Room.rooms(it.third)!!.values.flatten()) }.toSet()) {
            assertTrue("kind ${part.kind}", "\"${part.kind}\"" in view || part.kind == "start")
            if (part.kind == "do") assertTrue("do ${part.words[0]}", "\"${part.words[0]}\" ->" in rooms)
            if (part.kind == "each") assertTrue("each ${part.words[0]}", part.words[0] in from || "\"${part.words[0]}\" to" in rooms)
            val own = proofs.flatMap { all(Room.rooms(it.third)!!.values.flatten()) }.filter { it.kind == "input" || it.kind == "start" || it.kind == "switch" }.map { it.words[0] }
            for (word in part.words) Room.fill(word) { name ->
                assertTrue("{$name}", "\"$name\" to" in rooms || name in own || brought.values.any { name in it } || name == "word" || "." in name); "x"
            }
        }
        for (name in File(nums, "readings").readLines().filter { it.isNotBlank() && it.substringBefore("-") !in setOf("fact", "field", "handle", "count") })
            assertTrue(name, "\"$name\" to" in rooms)
        for (name in File(nums, "readings").readLines().filter { it.startsWith("count-") || it.startsWith("fact-") })
            assertTrue(name, name.substringAfter("-") in from || "\"${name.substringAfter("-")}\" to" in rooms)
    }

    @Test fun takesNumbersIntoTheWords() {
        // (room senses (row light "about % lux" 162) (text "90%"))
        fun hex(s: String) = "[#2 ${s.toByteArray().joinToString("") { "%02x".format(it) }}]"
        val said = "node (#16 (#16 ${hex("room")} ${hex("senses")} (#16 ${hex("row dim")} ${hex("light")} ${hex("about % lux")} [#4 a200]) (#16 ${hex("text")} ${hex("90%")})))"
        assertEquals(listOf(Part("row", setOf("dim"), listOf("light", "about 162 lux"), emptyList()), Part("text", emptySet(), listOf("90%"), emptyList())),
            Room.rooms(said)!!["senses"])
        for (fault in listOf("refused syntax", "node (#16 [#2 61", "node (#16 ^9)", "node [#4 05]")) assertNull(fault, Room.rooms(fault))
    }

    @Test fun fillsNamesOnceAndInsideNames() {
        val known = mapOf("id" to "7", "name.7" to "Mira {id}", "word" to "100%")
        fun look(name: String) = known[name].orEmpty()
        assertEquals("Mira {id} of 7", Room.fill("{name.{id}} of {id}", ::look))
        assertEquals("“100%” and  {open", Room.fill("“{word}” and {nothing} {open", ::look))
    }

    @Test fun opensListsAndChoices() {
        fun part(kind: String, vararg words: String, parts: List<Part> = emptyList()) = Part(kind, emptySet(), words.toList(), parts)
        val parts = listOf(part("each", "people", parts = listOf(
            part("is", "verdict.{name}", "affirm", parts = listOf(part("text", "{name}"))),
            part("unless", "stream", parts = listOf(part("say", "none"))),
            part("each", "stream", parts = listOf(part("chip", "{word}"))))))
        val lists = mapOf("people" to listOf(mapOf("name" to "you"), mapOf("name" to "sema", "stream" to "a, b")))
        val shown = Room.open(parts, emptyMap(), lists) { if (it == "verdict.you") "affirm" else "" }
        assertEquals(listOf("text you", "say you", "chip sema", "chip sema"), shown.map { "${it.part.kind} ${it.one["name"]}" })
        assertEquals(listOf("a", "b"), shown.mapNotNull { it.one["word"] })
    }

    @Test fun takesAListOutOfAnAnswer() {
        val said = """{"count":2,"items":[{"title":"A “river”","at":"2026-12-31T02:08:58+00:00","n":3,"more":{"x":1},"gone":null},{"title":"T10:20:30 is no day"}]}"""
        assertEquals(listOf(mapOf("title" to "A “river”", "at" to "2026-12-31T02:08:58+00:00", "at-day" to "31 Dec · 10:08", "n" to "3"), mapOf("title" to "T10:20:30 is no day")),
            Room.ones(said, "items", java.time.ZoneId.of("Asia/Makassar")))
        for (other in listOf("<html>", "{}", """{"items":3}""", "")) assertNull(other, Room.ones(other, "items"))
    }

    @Test fun givesReadingsByName() {
        val given = Room.given(listOf("glass", "count-people", "count-stars", "fact-link", "field-consent", "handle-friend", "new"),
            mapOf("glass" to 11), mapOf("link" to "x"), mapOf("consent" to "", "friend" to " mira "), mapOf("people" to listOf(emptyMap(), emptyMap()))) { it == "mira" }
        assertEquals(listOf(11, 2, null, 1, 0, 1, null), given)
    }
}
