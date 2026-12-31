package com.coherence.sema.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class SelfTest {
    @get:Rule val folder = TemporaryFolder()

    // As the program `gpu` answered on a Galaxy S23 Ultra.
    private val said = "node (#16 [#2 677075] [#2 416472656e6f2028544d2920373430] [#4 803040] [#4 00000008] [#4 6002] [#4 af3203] [#4 91c463] [#4 f7520b] [#4 0004] ^9)"

    @Test fun readsWhatTheGpuDid() {
        assertEquals(Self.Gpu("Adreno (TM) 740", "1.3.128", 128, 608, 209, 6538, 742, 1024, 1024), Self.gpu(said))
        for (other in listOf("fault (#16 [#2 766b] [#4 ff])", "node [#4 05]", "", said.replace("[#2 677075]", "[#2 677074]"), said.replace("[#4 6002] ", ""))) assertNull(other, Self.gpu(other))
    }

    // It is made for a phone, and must at least travel with what it reads.
    @Test fun theGpuProgramTravelsWhole() {
        val nums = File("build/nums/assets/nums")
        for (file in listOf("gpu.ck", "host/all.ck", "host/host.ck", "nums/arm.ck")) assertTrue(file, File(nums, file).length() > 0)
    }

    @Test fun saysAmountsSharesAndEndings() {
        assertEquals(listOf("0 B", "999 B", "1 KB", "999 KB", "5.7 MB", "48 MB", "1.3 GB"), listOf(0L, 999, 1_000, 999_999, 5_700_000, 48_120_000, 1_348_432_160).map(Self::amount))
        assertEquals(listOf("0.76", "0.00", "1.00", ""), listOf(Self.share(76, 100), Self.share(0, 9), Self.share(9, 9), Self.share(1, 0)))
        assertEquals(listOf(7, 0, null, null), listOf("7 %\n", "0 %", "", "closed").map(Self::busy))
        assertEquals(listOf("crashed", "closed to free memory", "updated", "closed by Android"), listOf(4, 3, 16, 999).map(Self::ending))
    }

    @Test fun keepsACrashInSight() {
        assertEquals(listOf(0, 1, 4), Self.telling(listOf("updated", "updated", "updated", "updated", "crashed", "updated")))
        assertEquals(listOf(0, 1, 2), Self.telling(List(6) { "crashed" }))
        assertEquals(emptyList<Int>(), Self.telling(emptyList()))
    }

    @Test fun countsHowProgramsDo() {
        val first = Nums.counted(null, "self", 30, null); val missed = Nums.counted(first, "self", 5000, "no answer in 5 seconds"); val again = Nums.counted(missed, "self", 28, null)
        assertEquals(Nums.Tally("self", 1, 1, 30, ""), first)
        assertEquals(Nums.Tally("self", 3, 2, 28, "no answer in 5 seconds"), again)
    }

    @Test fun letsGoOfWhatIsInstalled() {
        val names = listOf("sema-companion-6111.apk", "sema-companion-6122.apk", "sema-companion-6122.apk.part", "sema-companion-6130.apk", "sema-companion-6130.apk.part", "notes.txt")
        for (name in names) folder.newFile(name)
        SelfUpdate.tidy(folder.root, 6122)
        assertEquals(names.drop(3).toSet(), folder.root.list()!!.toSet())
        SelfUpdate.tidy(File(folder.root, "gone"), 6122)
    }
}
