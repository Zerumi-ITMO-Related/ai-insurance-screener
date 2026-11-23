package com.honestdamage.screener.config

data class AppConfig(
    val port: Int = 8080,
    val databaseUrl: String = "jdbc:postgresql://localhost:5432/insurance_screener",
    val databaseUser: String = "screener",
    val databasePassword: String = "change-me-local-only",
    val corsAllowedHosts: List<String> = listOf("localhost:5173", "127.0.0.1:5173"),
    val maxFiles: Int = 10,
    val maxFileBytes: Long = 20L * 1024 * 1024,
    val maxRequestBytes: Long = 100L * 1024 * 1024,
) {
    companion object {
        fun fromEnvironment(environment: Map<String, String> = System.getenv()): AppConfig =
            AppConfig(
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
            )
    }
}
