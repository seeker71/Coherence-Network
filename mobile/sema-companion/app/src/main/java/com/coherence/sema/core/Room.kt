package com.coherence.sema.core

// What a NUMS program says of a room: parts, each of a kind, with words, and parts inside it.
// Which parts there are and what they say is the program's; nums/README.md names the kinds.

data class Part(val kind: String, val tones: Set<String>, val words: List<String>, val parts: List<Part>)

// A part that stands on the screen, with the one of a list it stands for.
data class Shown(val part: Part, val one: Map<String, String>)

object Room {
    // (room name part ..) for each room; a % in the words of a part takes its next number.
    fun rooms(said: String): Map<String, List<Part>>? =
        (Nums.read(said) as? List<*>)?.filterIsInstance<List<*>>()?.filter { it.size >= 2 && it[0] == "room" && it[1] is String }
            ?.associate { it[1] as String to it.drop(2).mapNotNull(::part) }?.takeIf { it.isNotEmpty() }

    private fun part(said: Any?): Part? {
        val list = said as? List<*> ?: return null
        val names = (list.firstOrNull() as? String)?.split(" ") ?: return null
        val numbers = list.filterIsInstance<Long>().iterator()
        val words = list.drop(1).filterIsInstance<String>().map { Regex("%").replace(it) { if (numbers.hasNext()) "${numbers.next()}" else "%" } }
        return Part(names[0], names.drop(1).toSet(), words, list.drop(1).mapNotNull(::part))
    }

    // Puts what is known in place of {name}; a name may hold another, as in {name.{id}}. What was put in is not read again.
    fun fill(words: String, look: (String) -> String): String {
        val to = StringBuilder(); var i = 0
        while (i < words.length) {
            val end = if (words[i] == '{') closing(words, i) else -1
            if (end < 0) to.append(words[i++]) else { to.append(look(fill(words.substring(i + 1, end), look))); i = end + 1 }
        }
        return to.toString()
    }

    private fun closing(words: String, from: Int): Int {
        var open = 0
        for (i in from until words.length) { if (words[i] == '{') open++; if (words[i] == '}' && --open == 0) return i }
        return -1
    }

    // The parts that stand now: each repeats its parts for the ones of a list, or for the words of a text parted
    // by commas; when, unless, is and isnt stand or not by what a name holds.
    fun open(parts: List<Part>, one: Map<String, String>, lists: Map<String, List<Map<String, String>>>, look: (String) -> String): List<Shown> =
        parts.flatMap { part ->
            fun known(name: String) = one[name] ?: look(name)
            fun word(i: Int) = fill(part.words.getOrElse(i) { "" }, ::known)
            fun inside() = open(part.parts, one, lists, look)
            when (part.kind) {
                "each" -> (lists[word(0)] ?: known(word(0)).split(",").filter { it.isNotBlank() }.map { mapOf("word" to it.trim()) })
                    .flatMap { open(part.parts, one + it, lists, look) }
                "when" -> if (known(word(0)).isNotBlank()) inside() else emptyList()
                "unless" -> if (known(word(0)).isBlank()) inside() else emptyList()
                "is" -> if (known(word(0)) == word(1)) inside() else emptyList()
                "isnt" -> if (known(word(0)) != word(1)) inside() else emptyList()
                else -> listOf(Shown(part, one))
            }
        }

    // A list out of an answer of our API: each one's texts and numbers by name, and of a moment `at` also `at-day`, as here.
    fun ones(answer: String, list: String, zone: java.time.ZoneId = java.time.ZoneId.systemDefault()): List<Map<String, String>>? = try {
        val said = org.json.JSONObject(answer).getJSONArray(list)
        (0 until said.length()).mapNotNull { said.optJSONObject(it) }.map { one ->
            val words = LinkedHashMap<String, String>()
            for (name in one.keys()) when (val value = one.get(name)) {
                is String -> { words[name] = value; day(value, zone)?.let { words["$name-day"] = it } }
                is Number, is Boolean -> words[name] = "$value"
            }
            words
        }
    } catch (e: org.json.JSONException) { null }

    private fun day(moment: String, zone: java.time.ZoneId): String? = if (moment.length < 19 || moment[10] != 'T') null else try {
        java.time.OffsetDateTime.parse(moment).atZoneSameInstant(zone).format(java.time.format.DateTimeFormatter.ofPattern("d MMM · HH:mm", java.util.Locale.US))
    } catch (e: java.time.format.DateTimeParseException) { null }

    // The numbers a program is given, in the order of its file `readings`. The names say where they come from, so a
    // program can ask for the count of any list, or about any text or field, that this app holds.
    fun given(
        names: List<String>, numbers: Map<String, Int?>, texts: Map<String, String>, fields: Map<String, String>,
        lists: Map<String, List<Map<String, String>>>, handle: (String) -> Boolean,
    ): List<Int?> = names.map { name ->
        val of = name.substringAfter("-")
        fun yes(is_: Boolean) = if (is_) 1 else 0
        when (name.substringBefore("-", "")) {
            "count" -> lists[of]?.size
            "fact" -> yes(!texts[of].isNullOrBlank())
            "field" -> yes(!fields[of].isNullOrBlank())
            "handle" -> yes(handle(fields[of].orEmpty().trim()))
            else -> numbers[name]
        }
    }
}
