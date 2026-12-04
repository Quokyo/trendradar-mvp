"""Стартовый каталог отслеживаемых технологий."""
import re

# name, category, query (GitHub/HN), Stack Overflow tag
DEFAULT_TECHNOLOGIES = [
    ("Model Context Protocol", "AI и ML", "model context protocol", "model-context-protocol"),
    ("LangChain", "AI и ML", "langchain", "langchain"),
    ("PyTorch", "AI и ML", "pytorch", "pytorch"),
    ("Ollama", "AI и ML", "ollama", "ollama"),
    ("Rust", "Языки", "rust", "rust"),
    ("Go", "Языки", "golang", "go"),
    ("Kotlin", "Языки", "kotlin", "kotlin"),
    ("TypeScript", "Языки", "typescript", "typescript"),
    ("Zig", "Языки", "zig", "zig"),
    ("React", "Фронтенд", "react", "reactjs"),
    ("Svelte", "Фронтенд", "svelte", "svelte"),
    ("htmx", "Фронтенд", "htmx", "htmx"),
    ("jQuery", "Фронтенд", "jquery", "jquery"),
    ("FastAPI", "Бэкенд", "fastapi", "fastapi"),
    ("Spring Boot", "Бэкенд", "spring boot", "spring-boot"),
    ("Bun", "Бэкенд", "bun runtime", "bun"),
    ("PostgreSQL", "Данные", "postgresql", "postgresql"),
    ("ClickHouse", "Данные", "clickhouse", "clickhouse"),
    ("DuckDB", "Данные", "duckdb", "duckdb"),
    ("Kubernetes", "DevOps", "kubernetes", "kubernetes"),
    ("Terraform", "DevOps", "terraform", "terraform"),
    ("OpenTofu", "DevOps", "opentofu", "opentofu"),
    ("WebAssembly", "Платформы", "webassembly", "webassembly"),
    ("Flutter", "Мобильная разработка", "flutter", "flutter"),
]


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "tech"
