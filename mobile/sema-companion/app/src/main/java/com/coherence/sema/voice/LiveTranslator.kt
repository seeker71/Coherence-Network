package com.coherence.sema.voice

// LiveTranslator — on-device translation for the live transcript. Where the weights of the phone's own
// translator are here (core/Interpreting.kt) it does the work, from the language the ear hears in, the newest
// line first. Otherwise, and for a line it does not answer, ML Kit identifies the language of the line and
// translates it (its model downloads once, then runs offline). So a room speaking English, Indonesian, whatever — the Brazilian
// member reads it all in Portuguese, live, without the words ever leaving the phone.

import android.content.Context
import com.coherence.sema.core.Hearing
import com.coherence.sema.core.Interpreting
import com.google.mlkit.common.model.DownloadConditions
import com.google.mlkit.nl.languageid.LanguageIdentification
import com.google.mlkit.nl.translate.TranslateLanguage
import com.google.mlkit.nl.translate.Translation
import com.google.mlkit.nl.translate.Translator
import com.google.mlkit.nl.translate.TranslatorOptions

class LiveTranslator(private val context: Context) {
    @Volatile private var target: String = TranslateLanguage.PORTUGUESE
    private val translators = HashMap<String, Translator>()   // keyed by source language
    private val langId = LanguageIdentification.getClient()

    private class Line(val text: String, val onResult: (String) -> Unit)
    private val waiting = ArrayDeque<Line>()
    private val own = java.util.concurrent.Executors.newSingleThreadExecutor { Thread(it, "own-translator").apply { isDaemon = true } }

    fun setTarget(lang: String) {
        if (lang == target) return   // what is on its way in this language goes on
        target = lang
        synchronized(waiting) { waiting.clear() }
        synchronized(translators) { translators.values.forEach { it.close() }; translators.clear() }
    }
    fun target(): String = target

    fun translate(text: String, onResult: (String) -> Unit) {
        if (text.isBlank()) { onResult(""); return }
        synchronized(waiting) { waiting.addLast(Line(text, onResult)) }
        try { own.execute(::next) } catch (_: java.util.concurrent.RejectedExecutionException) { }
    }

    // Beside the screen: whether the weights are here is read from files, and a line takes seconds.
    private fun next() {
        val (line, to) = synchronized(waiting) { (waiting.removeLastOrNull() ?: return) to target }
        val said = try {
            val from = Hearing.chosen(context)?.second
            if (from == null || !Interpreting.ready(context)) null
            else if (Interpreting.code(from) == Interpreting.code(to)) line.text
            else Interpreting.say(context, line.text, from, to)?.text?.ifEmpty { null }
        } catch (e: java.io.IOException) { null }
        if (said != null) line.onResult(said) else byGoogle(line.text, line.onResult)
    }

    private fun byGoogle(text: String, onResult: (String) -> Unit) {
        langId.identifyLanguage(text).addOnSuccessListener { code ->
            val source = if (code == "und") TranslateLanguage.ENGLISH
                         else TranslateLanguage.fromLanguageTag(code) ?: TranslateLanguage.ENGLISH
            if (source == target) { onResult(text); return@addOnSuccessListener }
            val t = synchronized(translators) {
                translators.getOrPut(source) {
                    Translation.getClient(
                        TranslatorOptions.Builder()
                            .setSourceLanguage(source)
                            .setTargetLanguage(target)
                            .build()
                    )
                }
            }
            t.downloadModelIfNeeded(DownloadConditions.Builder().build())
                .addOnSuccessListener {
                    t.translate(text)
                        .addOnSuccessListener { onResult(it) }
                        .addOnFailureListener { onResult("") }
                }
                .addOnFailureListener { onResult("") }
        }.addOnFailureListener { onResult("") }
    }

    fun close() {
        synchronized(waiting) { waiting.clear() }
        own.execute { Interpreting.close() }; own.shutdown()
        synchronized(translators) { translators.values.forEach { it.close() }; translators.clear() }
        try { langId.close() } catch (_: Exception) {}
    }
}
