package com.focusai.mobile

import android.content.Context
import android.content.pm.ApplicationInfo
import androidx.core.content.edit
import org.json.JSONObject

/** What an app counts as. The keys are the PC's. */
enum class State(val key: String, val label: String) {
    FOCUSED("focused", "Focus"), NEUTRAL("neutral", "Neutral"), DISTRACTED("distracted", "Distracting");

    companion object {
        fun of(key: String?) = entries.find { it.key == key }
    }
}

private val WORK = setOf(
    "com.google.android.gm", "com.microsoft.office.outlook", "com.samsung.android.email.provider",
    "com.google.android.calendar", "com.google.android.apps.docs", "com.google.android.apps.docs.editors.docs",
    "com.google.android.apps.docs.editors.sheets", "com.google.android.apps.docs.editors.slides",
    "com.google.android.apps.tachyon", "com.google.android.apps.meetings", "com.google.android.apps.dynamite",
    "com.google.android.apps.classroom", "com.google.android.apps.tasks", "com.google.android.keep",
    "com.microsoft.teams", "com.microsoft.office.word", "com.microsoft.office.excel",
    "com.microsoft.office.powerpoint", "com.microsoft.office.officehubrow", "com.microsoft.office.onenote",
    "com.microsoft.skydrive", "com.slack", "us.zoom.videomeetings", "com.cisco.webex.meetings", "notion.id",
    "com.github.android", "com.atlassian.android.jira.core", "com.trello", "com.asana.app", "com.todoist",
    "com.dropbox.android", "com.evernote", "com.adobe.reader", "com.openai.chatgpt", "com.anthropic.claude",
)
private val DISTRACTING = setOf(
    "com.google.android.youtube", "com.instagram.android", "com.instagram.barcelona", "com.facebook.katana",
    "com.facebook.lite", "com.zhiliaoapp.musically", "com.ss.android.ugc.trill", "com.snapchat.android",
    "com.twitter.android", "com.reddit.frontpage", "com.pinterest", "com.netflix.mediaclient",
    "com.amazon.avod.thirdpartyclient", "in.startv.hotstar", "tv.twitch.android.app", "com.ninegag.android.app",
    "com.tumblr", "com.sharechat.app", "in.mohalla.video",
)
private val WORK_WORDS = setOf("mail", "email", "gmail", "outlook", "calendar", "jira", "slack")

/** What an app counts as until the user decides. Unknown apps are neutral, not guessed at. */
fun builtInState(packageName: String, label: String, systemCategory: Int): State {
    val name = packageName.lowercase()
    return when {
        name in WORK -> State.FOCUSED
        name in DISTRACTING -> State.DISTRACTED
        label.lowercase().split(Regex("[^\\p{L}\\p{N}]+")).any { it in WORK_WORDS } -> State.FOCUSED
        systemCategory == ApplicationInfo.CATEGORY_GAME || systemCategory == ApplicationInfo.CATEGORY_VIDEO -> State.DISTRACTED
        systemCategory == ApplicationInfo.CATEGORY_PRODUCTIVITY -> State.FOCUSED
        else -> State.NEUTRAL
    }
}

/**
 * The categories the user chose. They work without a PC; once one is
 * connected, its list is the shared one and changes made here are sent to it.
 */
class CategoryStore(context: Context) {
    private val preferences = context.getSharedPreferences("categories", Context.MODE_PRIVATE)

    fun chosen(): Map<String, State> = read("chosen")

    /** Choices that the PC hasn't been told about. */
    fun waiting(): Map<String, State> = read("waiting")

    @Synchronized
    fun choose(packageName: String, state: State) {
        val name = packageName.lowercase()
        write("chosen", chosen() + (name to state))
        write("waiting", waiting() + (name to state))
    }

    @Synchronized
    fun sent(categories: Map<String, State>) =
        write("waiting", waiting().filter { (name, state) -> categories[name] != state })

    @Synchronized
    fun follow(pc: Map<String, State>) = write("chosen", pc + waiting())

    /** A newly connected PC needs to hear every choice. */
    @Synchronized
    fun sendAll() = write("waiting", chosen())

    private fun read(name: String) = readCategories(JSONObject(preferences.getString(name, null) ?: "{}"))

    private fun write(name: String, categories: Map<String, State>) = preferences.edit {
        putString(name, JSONObject(categories.mapValues { it.value.key }).toString())
    }
}

fun readCategories(json: JSONObject): Map<String, State> =
    json.keys().asSequence().mapNotNull { name -> State.of(json.optString(name))?.let { name to it } }.toMap()
