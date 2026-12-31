package com.indieatelier.diagnostics

import java.io.BufferedWriter
import java.io.File
import java.io.FileOutputStream
import java.io.OutputStreamWriter
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Indie Atelier Shared Diagnostics & Maximal Logging Core (Kotlin/JVM + Android).
 * Thread-safe, chronological ring buffer, size-based rotation, permanent secret/path redaction.
 */
object IaDiagnosticsCore {
    enum class Level(val code: Char) { DEBUG('D'), INFO('I'), WARN('W'), ERROR('E') }

    const val MAX_RING_LINES = 2000
    private const val APP_LOG_MAX_BYTES = 2L * 1024 * 1024
    private const val APP_LOG_BACKUPS = 5
    private const val VERBOSE_LOG_MAX_BYTES = 5L * 1024 * 1024
    private const val VERBOSE_LOG_BACKUPS = 3

    val sessionId: String = UUID.randomUUID().toString().replace("-", "").take(8)
    @Volatile var maxLogsEnabled: Boolean = true // Indefinite test phase

    private val lock = Any()
    private val ring = ArrayDeque<String>(MAX_RING_LINES)
    private val writerExec = Executors.newSingleThreadExecutor { r ->
        Thread(r, "ia-diag-writer").apply { isDaemon = true }
    }
    private val isoFmt = object : ThreadLocal<SimpleDateFormat>() {
        override fun initialValue() = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSXXX", Locale.US)
    }

    private var logDir: File? = null
    private var appName: String = "IndieAtelierApp"
    private var appVersion: String = "1.0.0"
    private var appBuild: String = "1"
    private var appWriter: BufferedWriter? = null
    private var verboseWriter: BufferedWriter? = null
    private var initialized = false

    private val homeDir: String = System.getProperty("user.home").orEmpty()
    private val userName: String = runCatching { File(homeDir).name }.getOrDefault("")
    private val secretPatterns = listOf(
        Regex("AIza[0-9A-Za-z_\\-]{35}") to "<GEMINI_KEY>",
        Regex("([?&](?:key|api_key|token|secret|password|auth)=)[^&\\s\"']+", RegexOption.IGNORE_CASE) to "$1<REDACTED>",
        Regex("(Bearer\\s+)[A-Za-z0-9._\\-+/=]+", RegexOption.IGNORE_CASE) to "$1<REDACTED>",
        Regex("(DeepL-Auth-Key\\s+)[A-Za-z0-9._\\-:]+", RegexOption.IGNORE_CASE) to "$1<REDACTED>",
        Regex("\\br8_[A-Za-z0-9_]{10,}") to "<REPLICATE_TOKEN>",
        Regex("\\bsn_owner_[A-Za-z0-9_]{8,}") to "<SN_OWNER_KEY>",
        Regex("(\"(?:cloud_key|api_key|geminiApiKey|cloudTtsApiKey|token|secret|password)\"\\s*:\\s*\")[^\"]*\"", RegexOption.IGNORE_CASE) to "$1<REDACTED>\""
    )

    fun redact(text: String): String {
        if (text.isEmpty()) return ""
        var s = text
        for ((pat, repl) in secretPatterns) {
            s = pat.replace(s, repl)
        }
        if (homeDir.length > 3) {
            s = s.replace(homeDir, "~").replace(homeDir.replace('\\', '/'), "~")
        }
        if (userName.length > 1) {
            s = s.replace("/Users/$userName", "/Users/<user>")
                .replace("/home/$userName", "/home/<user>")
                .replace("\\Users\\$userName", "\\Users\\<user>")
        }
        return s
    }

    fun init(
        dir: File,
        name: String,
        version: String,
        build: String,
        maxLogs: Boolean = true
    ) {
        synchronized(lock) {
            logDir = dir.apply { mkdirs() }
            File(dir, "crashes").mkdirs()
            appName = name
            appVersion = version
            appBuild = build
            maxLogsEnabled = maxLogs
            if (!initialized) {
                initialized = true
                installCrashHandler()
            }
        }
        i("APP", "=== $appName v$appVersion (build $appBuild) session=$sessionId maxLogs=$maxLogsEnabled ===")
    }

    fun d(tag: String, msg: String) {
        if (maxLogsEnabled) emit(Level.DEBUG, tag, msg)
    }

    fun i(tag: String, msg: String) = emit(Level.INFO, tag, msg)
    fun w(tag: String, msg: String) = emit(Level.WARN, tag, msg)

    fun e(tag: String, msg: String, err: Throwable? = null) {
        val full = if (err != null) {
            val frames = err.stackTrace.take(5).joinToString(" | ") { "${it.className.substringAfterLast('.')}.${it.methodName}:${it.lineNumber}" }
            "$msg | ${err::class.java.simpleName}: ${err.message} [$frames]"
        } else msg
        emit(Level.ERROR, tag, full)
    }

    fun domainEvent(eventName: String, level: Level = Level.INFO, vararg fields: Pair<String, Any?>) {
        if (level == Level.DEBUG && !maxLogsEnabled) return
        val payload = fields.mapNotNull { (k, v) -> v?.let { "$k=$it" } }.joinToString(" ")
        emit(level, eventName.substringBefore('.'), "[$eventName] $payload")
    }

    inline fun <T> timed(tag: String, label: String, block: () -> T): T {
        val t0 = System.nanoTime()
        return try {
            block().also {
                val ms = (System.nanoTime() - t0) / 1_000_000L
                i(tag, "$label in ${ms}ms")
            }
        } catch (t: Throwable) {
            val ms = (System.nanoTime() - t0) / 1_000_000L
            e(tag, "$label failed after ${ms}ms", t)
            throw t
        }
    }

    private fun emit(level: Level, tag: String, msg: String) {
        val ts = isoFmt.get()?.format(Date()) ?: ""
        val cleanTag = tag.take(10).uppercase(Locale.US).padEnd(8)
        val cleanMsg = redact(msg.replace('\n', ' ').replace('\r', ' '))
        val line = "$ts ${level.code} [$sessionId] $cleanTag $cleanMsg"
        synchronized(lock) {
            if (ring.size >= MAX_RING_LINES) ring.removeFirst()
            ring.addLast(line)
        }
        writerExec.execute {
            writeToFile(line, level)
        }
    }

    private fun writeToFile(line: String, level: Level) {
        val dir = logDir ?: return
        runCatching {
            if (maxLogsEnabled) {
                val vf = File(dir, "verbose.log")
                rotateIfNeeded(vf, VERBOSE_LOG_MAX_BYTES, VERBOSE_LOG_BACKUPS) {
                    verboseWriter?.close(); verboseWriter = null
                }
                val vw = verboseWriter ?: BufferedWriter(OutputStreamWriter(FileOutputStream(vf, true), Charsets.UTF_8)).also { verboseWriter = it }
                vw.write(line); vw.newLine(); vw.flush()
            }
            if (level != Level.DEBUG) {
                val af = File(dir, "app.log")
                rotateIfNeeded(af, APP_LOG_MAX_BYTES, APP_LOG_BACKUPS) {
                    appWriter?.close(); appWriter = null
                }
                val aw = appWriter ?: BufferedWriter(OutputStreamWriter(FileOutputStream(af, true), Charsets.UTF_8)).also { appWriter = it }
                aw.write(line); aw.newLine(); aw.flush()
            }
        }
    }

    private fun rotateIfNeeded(file: File, maxBytes: Long, backups: Int, closeCurrent: () -> Unit) {
        if (!file.exists() || file.length() < maxBytes) return
        closeCurrent()
        for (i in backups downTo 1) {
            val src = if (i == 1) file else File(file.parentFile, "${file.name}.${i - 1}")
            val dst = File(file.parentFile, "${file.name}.$i")
            if (dst.exists()) dst.delete()
            if (src.exists()) src.renameTo(dst)
        }
    }

    fun recentLinesChronological(limit: Int = 1000): List<String> = synchronized(lock) {
        if (ring.size <= limit) ring.toList() else ring.drop(ring.size - limit)
    }

    fun collectDesktopHeader(dataDir: File? = null): Map<String, String> {
        val osName = System.getProperty("os.name").orEmpty()
        val osLow = osName.lowercase(Locale.US)
        val map = linkedMapOf<String, String>(
            "app" to appName,
            "version" to "$appVersion (build $appBuild)",
            "session" to sessionId,
            "os" to "$osName ${System.getProperty("os.version")} (${System.getProperty("os.arch")})",
            "java" to "${System.getProperty("java.version")} (${System.getProperty("java.vendor")})",
            "cores" to Runtime.getRuntime().availableProcessors().toString(),
            "maxHeapMB" to (Runtime.getRuntime().maxMemory() / (1024 * 1024)).toString(),
            "locale" to Locale.getDefault().toLanguageTag(),
            "skiaApi" to System.getProperty("skiko.renderApi").orEmpty(),
            "maxLogs" to maxLogsEnabled.toString()
        )
        dataDir?.let { map["dataFreeGB"] = "%.2f".format(Locale.US, it.usableSpace / (1024.0 * 1024.0 * 1024.0)) }
        when {
            osLow.contains("mac") -> {
                map["swVers"] = runQuiet("sw_vers").replace('\n', ' ')
                val rawRos = runQuiet("sysctl", "-n", "sysctl.proc_translated")
                map["rosetta"] = if (rawRos == "1") "1" else "0"
                val appPath = System.getProperty("compose.application.resources.dir").orEmpty()
                map["appTranslocation"] = appPath.contains("/AppTranslocation/").toString()
            }
            osLow.contains("win") -> {
                map["nonAsciiHome"] = homeDir.any { it.code > 127 }.toString()
            }
            else -> {
                val rel = runCatching {
                    File("/etc/os-release").takeIf { it.exists() }?.readLines()
                        ?.firstOrNull { it.startsWith("PRETTY_NAME=") }?.substringAfter('=')?.trim('"', ' ')
                }.getOrNull().orEmpty()
                map["distro"] = rel
                map["sessionType"] = System.getenv("XDG_SESSION_TYPE").orEmpty()
            }
        }
        return map
    }

    private fun runQuiet(vararg cmd: String): String = runCatching {
        val p = ProcessBuilder(*cmd).redirectErrorStream(true).start()
        val out = p.inputStream.bufferedReader().readText().trim()
        p.waitFor(2, java.util.concurrent.TimeUnit.SECONDS)
        out
    }.getOrDefault("")

    private fun installCrashHandler() {
        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            runCatching {
                val dir = logDir?.let { File(it, "crashes").apply { mkdirs() } }
                val sw = StringWriter()
                throwable.printStackTrace(PrintWriter(sw))
                val ts = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
                val text = buildString {
                    appendLine("=== $appName v$appVersion (build $appBuild) Crash ($ts) thread=${thread.name} session=$sessionId ===")
                    appendLine(redact(sw.toString()))
                    appendLine("\n=== Last 150 lines ===")
                    recentLinesChronological(150).forEach { appendLine(it) }
                }
                dir?.let { File(it, "crash_${ts}_$sessionId.log").writeText(text, Charsets.UTF_8) }
                e("CRASH", "Uncaught on ${thread.name}", throwable)
            }
            prev?.uncaughtException(thread, throwable)
        }
    }

    fun exportDiagnosticsZip(outFile: File, headerText: String, extraFiles: List<File> = emptyList()): File {
        outFile.parentFile?.mkdirs()
        ZipOutputStream(FileOutputStream(outFile)).use { zos ->
            zos.putNextEntry(ZipEntry("report.txt"))
            zos.write(redact(headerText).toByteArray(Charsets.UTF_8))
            zos.closeEntry()

            zos.putNextEntry(ZipEntry("ring_recent.log"))
            zos.write(recentLinesChronological(MAX_RING_LINES).joinToString("\n").toByteArray(Charsets.UTF_8))
            zos.closeEntry()

            logDir?.let { dir ->
                for (base in listOf("app.log", "verbose.log")) {
                    val files = (5 downTo 1).map { File(dir, "$base.$it") }.filter { it.isFile } +
                        listOf(File(dir, base)).filter { it.isFile }
                    if (files.isNotEmpty()) {
                        zos.putNextEntry(ZipEntry(base))
                        files.forEach { f ->
                            zos.write("=== ${f.name} ===\n".toByteArray(Charsets.UTF_8))
                            zos.write(redact(f.readText(Charsets.UTF_8)).toByteArray(Charsets.UTF_8))
                            zos.write("\n".toByteArray(Charsets.UTF_8))
                        }
                        zos.closeEntry()
                    }
                }
                File(dir, "crashes").takeIf { it.isDirectory }?.listFiles()?.sortedBy { it.name }?.takeLast(5)?.forEach { cf ->
                    zos.putNextEntry(ZipEntry("crashes/${cf.name}"))
                    zos.write(redact(cf.readText(Charsets.UTF_8)).toByteArray(Charsets.UTF_8))
                    zos.closeEntry()
                }
            }
            extraFiles.filter { it.isFile }.forEach { ef ->
                zos.putNextEntry(ZipEntry("extra/${ef.name}"))
                zos.write(redact(ef.readText(Charsets.UTF_8)).toByteArray(Charsets.UTF_8))
                zos.closeEntry()
            }
        }
        return outFile
    }
}
