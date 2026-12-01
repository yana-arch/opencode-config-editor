# OMP Model Roles Browser & Batch Assignment Design

- **Date**: 2026-12-01
- **Adapter**: `oh-my-pi` (`src/adapters/omp/`)
- **Goal**: Make assigning/tuning `modelRoles` and `retry.fallbackChains` fast and data-safe across all OMP model sources (`models.yml`, `~/.omp/agent/models.db`, and `web/*`), supporting multi-criteria filtering and batch multi-role assignment.

## 1. Data Safety & Lossless Handling
1. **`split_role_model` / `join_role_model`**:
   - Only split a trailing `:suffix` when `suffix` is a known OMP thinking/tier suffix (`off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, `auto`, `free`), preserving model IDs with embedded slashes (`nous-portal/stealth/space-bunny-alpha`) or colons.
   - Untouched role rows preserve their exact original raw string verbatim on `collect()`.
2. **Read-only `models.db` access**:
   - Open `~/.omp/agent/models.db` strictly with SQLite URI `?mode=ro` (`sqlite3.connect(..., uri=True)`), catching `sqlite3.Error` / `OSError` / `ValueError` so missing, locked, or corrupt caches never block the editor.
   - Normalize provider ID from `model["provider"]` (fallback: `provider_id.split(":", 1)[0]`). Deduplicate `(provider, id)` with precedence `custom` (`models.yml`) > `cached` (`models.db`) > `web` (`web/*`).
3. **Automatic Backup Before Write**:
   - `OmpLayeredConfig` creates timestamped `.bak-<YYYYMMDD-HHMMSS>` backups in `USER_CONFIG_DIR / "backups"` before atomic writes (`config.yml`, `models.yml`, `mcp.json`, profile `config.yml`), complementing `parse_errors` guards.

## 2. UI Design (`OmpModelRolesTab` + `OmpModelBrowserPanel`)
- **Left Pane (Roles & Fallback Chains)**:
  - Scope selector (`user`, `project`, `profile:*`) and quick scalars (`defaultThinkingLevel`, `modelRoleStorage`, `advisor.enabled`, `memory.backend`).
  - Roles table: `[Select (checkbox), Role, Model (provider/model), Thinking]`, with quick-select buttons (`Select all`, `Clear selection`, `+ Add role`, `Remove`).
  - Ordered `retry.fallbackChains` list editor for the focused role (`Up`, `Down`, `Remove item`).
- **Right Pane (`OmpModelBrowserPanel`)**:
  - Multi-criteria filter bar: multi-token fuzzy search (`id`, `name`, `provider`), `Provider` combo, Source filter (`All`, `Custom`, `Cached`, `Web`), capability toggles (`Reasoning`, `Vision`, `Free`), and `Match role` smart preset.
  - Results table (`[Model, Source, Caps, Context, $/1M]`, capped display rows with total counter).
  - Apply bar: Thinking mode (`Keep each role's thinking`, `Apply :<level>`, `Clear :thinking`), dynamic primary button (`Assign to N selected roles` / `Assign to role '<name>'`), and `+ Add to Fallback Chain`.
