package com.coherence.sema.core

import com.coherence.sema.core.Hearing.Pack
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.util.Locale

class HearingTest {
    private val packs = Hearing.packs(File("build/nums/assets/nums/hear/packs").readText())
    private fun chosen(tag: String, vararg here: String) = Hearing.choose(packs, Locale.forLanguageTag(tag)) { it.name in here }?.let { it.first.name to it.second }

    @Test fun knowsThePacksThereAre() {
        assertEquals(12, packs.size); assertEquals(12, packs.map { it.digest }.toSet().size)
        assertEquals(listOf("en", "es", "it", "pt"), packs.first { it.name == "en-es-it-pt" }.languages)
        for (other in listOf("", "node [#4 05]", "fault (#16 [#2 766b])", "node (#16 (#16 [#2 2e2e2f61] [#2 6162] [#2 656e]))")) assertEquals(other, emptyList<Pack>(), Hearing.packs(other))
    }

    @Test fun choosesByTheLanguageOfThePhone() {
        assertEquals("en-ru-uk" to "en", chosen("en-US")); assertEquals("fr-de" to "de", chosen("de-CH")); assertEquals("en-es-it-pt" to "pt", chosen("pt-BR"))
        assertEquals("zh" to "zh-Hans", chosen("zh-CN")); assertEquals("zh" to "zh-Hant", chosen("zh-TW")); assertEquals("zh" to "zh-Hant", chosen("zh-Hant-SG"))
        assertEquals("ar" to "ar-EG", chosen("ar-EG")); assertEquals("ar" to "ar", chosen("ar-SA")); assertEquals("id-ms" to "id", chosen("id-ID"))
        assertNull(chosen("ja-JP"))
        // One that is here is taken before one that would have to come.
        assertEquals("en-es-it-pt" to "en", chosen("en-GB", "en-es-it-pt")); assertEquals("fr-de" to "de", chosen("de", "en-es-it-pt"))
        assertEquals("English, Spanish, Italian, Portuguese", Hearing.speaks(packs.first { it.name == "en-es-it-pt" }))
    }

    @Test fun asksWithAFolderALanguageAndTheSound() {
        val all = Hearing.asked("/a/b", "de", shortArrayOf(1, -2, 300))
        assertEquals(528 + 6, all.size)
        assertArrayEquals(byteArrayOf(4) + "/a/b".toByteArray() + byteArrayOf(2) + "de".toByteArray() + byteArrayOf(0), all.copyOf(9))
        assertArrayEquals(byteArrayOf(3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, -2, -1, 44, 1), all.copyOfRange(512, 534))
        assertEquals(528 + 2 * Hearing.LONGEST, Hearing.asked("/a", "de", ShortArray(Hearing.LONGEST + 5)).size)
        assertThrows(IllegalArgumentException::class.java) { Hearing.asked("/" + "a".repeat(250), "de", ShortArray(1)) }
    }

    // As the program `hear` answered on an SM-S918U1.
    @Test fun readsWhatWasHeard() {
        assertEquals(Hearing.Heard("Das Wasser", 1255), Hearing.heard("node (#16 [#2 6865617264] [#2 20446173205761737365722020] [#4 2e] [#4 a500] [#4 48] [#4 1a01] [#4 8503])"))
        assertEquals("", Hearing.heard("node (#16 [#2 6865617264] [#2] [#4] [#4 05] [#4 01] [#4 01] [#4 01])")!!.text)
        for (other in listOf("", "fault [#2 6b696e64]", "node (#16 [#2 6865617264] [#2 61])", "node (#16 [#2 67707500] [#2 61] [#4] [#4] [#4] [#4] [#4])")) assertNull(other, Hearing.heard(other))
    }

    @Test fun keepsOnlyRecords() {
        assertArrayEquals("CKNODES\n".toByteArray() + byteArrayOf(-1), Hearing.records("node [#1 434b4e4f4445530aff]"))
        for (other in listOf("", "node [#1 00ff]", "node [#2 434b4e4f4445530a]", "fault [#1 434b4e4f4445530a]", "node [#1 434b4e4f4445530]")) assertNull(other, Hearing.records(other))
    }

    @Test fun knowsAPackByItsDigestAndRefusesTooMuch() {
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", Hearing.digest("abc".byteInputStream()))
        val out = java.io.ByteArrayOutputStream(); Hearing.copy(ByteArray(100_000) { 7 }.inputStream(), out, 100_000); assertEquals(100_000, out.size())
        assertThrows(java.io.IOException::class.java) { Hearing.copy(ByteArray(100_001).inputStream(), java.io.ByteArrayOutputStream(), 100_000) }
    }

    // What the kernels are asked by travels with the app, and only what is made of the source beside it.
    @Test fun theKernelsCameAlong() {
        val here = File("build/nums/assets/nums/hear").listFiles()!!.filter { it.extension == "spv" }
        assertEquals(16, here.size)
        for (kernel in here) assertArrayEquals(kernel.name, byteArrayOf(3, 2, 0x23, 7), kernel.readBytes().copyOf(4))
        assertTrue(File("../nums/hear/made-of").readText().trim() == Hearing.digest(File("../nums/hear/hear.comp").inputStream()))
    }
}
