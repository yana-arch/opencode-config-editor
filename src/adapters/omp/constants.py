# oh-my-pi (omp) config constants and curated fallback metadata.
#
# Verified against omp/18.1.10 (`omp config path`, `omp config list --json`,
# `omp config list`, and ~/.omp/agent/{config.yml,models.yml,mcp.json}).

APP_NAME_OMP = "omp-config-editor"

OMP_CONFIG_ENV = ("PI_CODING_AGENT_DIR", "OMP_CONFIG_DIR")
OMP_SCHEMA_CACHE = USER_CONFIG_DIR / "omp-config-schema.json"

OMP_THINKING_LEVELS = (
    "off", "minimal", "low", "medium", "high", "xhigh", "max", "auto",
)

OMP_ROLE_THINKING_SUFFIXES = OMP_THINKING_LEVELS + ("free",)

OMP_WEB_PROVIDERS = (
    "web/tinyfish", "web/exa", "web/zai", "web/jina", "web/kagi",
    "web/tavily", "web/firecrawl", "web/brave", "web/kimi", "web/parallel",
    "web/synthetic", "web/searxng", "web/startpage", "web/duckduckgo",
    "web/ecosia", "web/google", "web/mojeek", "web/public", "web/ollama",
)

OMP_MODEL_ROLES = (
    "default", "plan", "advisor", "smol", "slow", "tiny",
    "task", "web", "vision", "judge", "commit", "review", "compaction",
)

OMP_MODEL_APIS = (
    "openai-completions",
    "openai-responses",
    "anthropic-messages",
    "google-generative-ai",
    "bedrock-converse-stream",
    "azure-openai-responses",
    "openai-codex-responses",
)

OMP_MCP_TYPES = ("stdio", "http", "sse")

# Curated enum choices for keys whose allowed values are omitted in
# `omp config list` human output (or when `omp` binary is absent).
OMP_FALLBACK_ENUMS = {
    "defaultThinkingLevel": list(OMP_THINKING_LEVELS),
    "modelRoleStorage": ["global", "project"],
    "providers.openai-codex.codeMode": ["auto", "on", "off"],
}

# Minimal fallback schema used when neither `omp` CLI nor cache is available.
OMP_BUILTIN_SCHEMA = {
    "defaultThinkingLevel": {
        "type": "enum",
        "description": "Default thinking level for models that support reasoning.",
        "enum": list(OMP_THINKING_LEVELS),
    },
    "modelRoleStorage": {
        "type": "enum",
        "description": "Where model role assignments are stored.",
        "enum": ["global", "project"],
    },
    "hideThinkingBlock": {
        "type": "boolean",
        "description": "Hide thinking blocks in TUI output.",
    },
    "advisor.enabled": {
        "type": "boolean",
        "description": "Enable advisor passive review.",
    },
    "theme.dark": {
        "type": "string",
        "description": "Dark theme name.",
    },
    "theme.light": {
        "type": "string",
        "description": "Light theme name.",
    },
    "bash.gitGuard": {
        "type": "boolean",
        "description": "Guard destructive git commands.",
    },
    "update.auto": {
        "type": "boolean",
        "description": "Automatically check/apply updates.",
    },
    "memory.backend": {
        "type": "string",
        "description": "Memory backend name.",
    },
    "compaction.enabled": {
        "type": "boolean",
        "description": "Enable automatic context compaction.",
    },
}

OMP_CONFIG_TOP_KEYS = {
    "setupVersion", "modelRoles", "modelRoleStorage", "defaultThinkingLevel",
    "theme", "hideThinkingBlock", "advisor", "dev", "retry", "memory",
    "mnemopi", "autolearn", "bashInterceptor", "task", "bash", "update",
    "compaction", "memories", "tools", "images", "tui", "skills", "statusLine",
    "read", "edit", "searxng", "display", "ttsr", "lsp", "shellMinimizer",
    "browser", "model", "eval", "commit", "gc", "providers", "hindsight",
    "extensions", "disabledProviders", "autoResume", "power", "auth", "tts",
}

OMP_MODELS_TOP_KEYS = {"providers"}

OMP_MCP_TOP_KEYS = {"$schema", "mcpServers", "disabledServers"}
