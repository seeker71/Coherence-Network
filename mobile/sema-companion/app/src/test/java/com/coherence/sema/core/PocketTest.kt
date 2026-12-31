package com.coherence.sema.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.security.KeyPairGenerator
import java.security.Signature
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class PocketTest {
    private val whole = listOf("ice/seed.ck", "form/print.ck", "version", "needs", "proofs")

    private fun zip(names: List<String>): ByteArray = ByteArrayOutputStream().also { to ->
        ZipOutputStream(to).use { for (n in names) { it.putNextEntry(ZipEntry(n)); it.write(n.toByteArray()); it.closeEntry() } }
    }.toByteArray()

    @Test fun takesOnlyWhatTheKeySigned() {
        val keys = KeyPairGenerator.getInstance("RSA").apply { initialize(2048) }
        val own = keys.generateKeyPair(); val other = keys.generateKeyPair(); val bytes = "programs".toByteArray()
        val signature = Signature.getInstance("SHA256withRSA").run { initSign(own.private); update(bytes); sign() }
        assertTrue(Pocket.signed(bytes, signature, own.public))
        assertFalse(Pocket.signed(bytes, signature, other.public))
        assertFalse(Pocket.signed("programz".toByteArray(), signature, own.public))
        assertFalse(Pocket.signed(bytes, ByteArray(3), own.public))
    }

    @Test fun unpacksPlainNamesOnly() {
        assertEquals(whole + "rooms/sema.ck", Pocket.unpacked(zip(whole + "rooms/sema.ck")).keys.toList())
        for (bad in listOf("../version", "/etc/x", "a/b/c.ck", "a/../b", ".x"))
            assertThrows(bad, IllegalArgumentException::class.java) { Pocket.unpacked(zip(whole + bad)) }
        assertThrows(IllegalArgumentException::class.java) { Pocket.unpacked(zip(whole.drop(1))) }
    }

    @Test fun readsTheProofs() {
        val (program, given, want) = Pocket.proofs("journey-phase.ck 03ee01 node [#4 d300]\n").single()
        assertEquals("journey-phase.ck", program)
        assertArrayEquals(byteArrayOf(3, 0xee.toByte(), 1), given)
        assertEquals("node [#4 d300]", want)
    }
}
