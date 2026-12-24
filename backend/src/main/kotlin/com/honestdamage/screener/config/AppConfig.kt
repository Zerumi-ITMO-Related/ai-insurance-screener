package com.honestdamage.screener.config

data class AppConfig(
    // Локальный адрес по умолчанию: без аутентификации backend нельзя поднимать на весь
    // сетевой интерфейс (0.0.0.0), а `embeddedServer(port = …)` именно так и делает.
    val host: String = "127.0.0.1",
    val port: Int = 8080,
    val databaseUrl: String = "jdbc:postgresql://localhost:5432/insurance_screener",
    val databaseUser: String = "screener",
    val databasePassword: String = "change-me-local-only",
    val corsAllowedHosts: List<String> = listOf("localhost:5173", "127.0.0.1:5173"),
    val maxFiles: Int = 10,
    val maxFileBytes: Long = 20L * 1024 * 1024,
    val maxRequestBytes: Long = 100L * 1024 * 1024,
    // HTTP-адрес AI-сервиса (`ai/service/app.py`), null = AI не подключён. Значение
    // из `AI_SERVICE_URL`: backend обязан отдавать Unavailable с явной причиной, а не
    // placeholder без ссылки.
    val aiServiceUrl: String? = null,
    // Инференс на M1 идёт в один процесс (AGENTS.md «Локальность моделей»), поэтому
    // запрос к CV может занимать десятки секунд.
    val aiTimeoutSeconds: Int = 120,
) {
    companion object {
        fun fromEnvironment(environment: Map<String, String> = System.getenv()): AppConfig =
            AppConfig(
                host = environment["HOST"]?.trim()?.takeIf { it.isNotEmpty() } ?: "127.0.0.1",
                port = environment["PORT"]?.toIntOrNull() ?: 8080,
                databaseUrl = environment["DATABASE_URL"]
                    ?: "jdbc:postgresql://localhost:5432/insurance_screener",
                databaseUser = environment["DATABASE_USER"] ?: "screener",
                databasePassword = environment["DATABASE_PASSWORD"] ?: "change-me-local-only",
                corsAllowedHosts = environment["CORS_ALLOWED_HOSTS"]
                    ?.split(",")
                    ?.map(String::trim)
                    ?.filter(String::isNotEmpty)
                    ?: listOf("localhost:5173", "127.0.0.1:5173"),
                // Пустая строка — это «не подключено», а не «адрес пустой»: backend обязан
                // отдать Unavailable, а не падать на запросе к пустому URL.
                aiServiceUrl = environment["AI_SERVICE_URL"]?.trim()?.takeIf { it.isNotEmpty() },
                aiTimeoutSeconds = environment["AI_TIMEOUT_SECONDS"]?.toIntOrNull() ?: 120,
            )
    }
}
