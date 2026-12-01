"""Native OpenCode V2 config helpers (pure Python, no Qt).

Source of truth: https://opencode.ai/docs/config, /docs/migrate-v1,
/docs/cli/config and the published JSON schemas at https://opencode.ai/config.json
and https://opencode.ai/v2/cli.json.

The functions here never mutate their input.  They return ``(data, notes)``
where ``notes`` explains every legacy field that was renamed or dropped, so the
UI can show an honest migration preview.
"""
from copy import deepcopy

CONFIG_V2_SCHEMA = "https://opencode.ai/config.json"
CLI_V2_SCHEMA = "https://opencode.ai/v2/cli.json"

# Keys that only exist in native V2 configuration.
CONFIG_V2_ONLY_KEYS = {
    "update", "policies", "permissions", "agents", "commands", "providers",
    "plugins", "snapshots", "media", "references", "timezone", "automations",
    "websearch", "warming", "worktree", "default_agent",
}

# V1 top-level keys with a documented V2 equivalent or that V2 ignores.
CONFIG_LEGACY_KEYS = {
    "autoupdate", "snapshot", "agent", "mode", "command", "provider", "plugin",
    "permission", "tools", "attachment", "reference", "small_model",
    "subagent_depth", "logLevel", "server", "enabled_providers",
    "disabled_providers",
}

CLI_V2_KEYS = {
    "$schema", "theme", "keybinds", "plugins", "leader", "scroll", "attention",
    "diffs", "terminal", "prompt", "session", "tabs", "mini", "debug",
    "experimental", "animations", "highlights", "mouse", "cursor",
}

CLI_LEGACY_KEYS = {
    "theme", "plugin", "plugin_enabled", "keybinds", "diff_style",
    "leader_timeout", "scroll_speed", "scroll_acceleration", "attention",
    "prompt", "mouse", "cursor", "leader",
}

# V1 permission actions renamed in V2.
PERMISSION_ACTION_RENAME = {
    "bash": "shell", "task": "subagent", "write": "edit", "patch": "edit",
}

PROVIDER_ID_RENAME = {
    "azure-cognitive-services": "azure",
    "google-vertex-anthropic": "google-vertex",
}

OAUTH_FIELD_RENAME = {
    "clientId": "client_id", "clientSecret": "client_secret",
    "callbackPort": "callback_port", "redirectUri": "redirect_uri",
}

# V1 provider-model fields V2 intentionally ignores.
IGNORED_MODEL_FIELDS = {
    "release_date", "attachment", "reasoning", "temperature", "experimental",
}

SETTINGS_KEYS = {
    "apiKey", "baseURL", "enterpriseUrl", "timeout", "headerTimeout",
    "chunkTimeout",
}


def _note(notes, key, message):
    notes.append(f"{key}: {message}")


def is_native_v2(data):
    """True when *data* uses native V2 syntax (V1 fields are still accepted)."""
    if not isinstance(data, dict):
        return False
    # A dict-valued `permissions` belongs to OpenClaude settings; only the
    # V2 ordered array is an OpenCode V2 marker.
    if (CONFIG_V2_ONLY_KEYS - {"permissions", "policies"}).intersection(data):
        return True
    if isinstance(data.get("permissions"), list) or isinstance(data.get("policies"), list):
        return True
    mcp = data.get("mcp")
    if isinstance(mcp, dict) and "servers" in mcp:
        return True
    comp = data.get("compaction")
    if isinstance(comp, dict) and ("keep" in comp or "buffer" in comp):
        return True
    skills = data.get("skills")
    if isinstance(skills, list):
        return True
    exp = data.get("experimental")
    if isinstance(exp, dict) and ("todo" in exp or "subagent_depth" in exp):
        return True
    agents = data.get("agents")
    if isinstance(agents, dict) and any(
            isinstance(a, dict) and ("system" in a or "steps" in a or "disabled" in a)
            for a in agents.values()):
        return True
    return False


def is_native_cli(data):
    """True when a client settings file uses the native V2 cli.json shape."""
    if not isinstance(data, dict):
        return False
    if "$schema" in data and "cli.json" in str(data["$schema"]):
        return True
    theme = data.get("theme")
    if isinstance(theme, dict):
        return True
    if isinstance(data.get("plugins"), list) and any(
            isinstance(p, dict) or (isinstance(p, str) and (
                p.startswith("-") or p.startswith(".") or p.startswith("/")
                or p.startswith("file:") or "@" in p))
            for p in data["plugins"]):
        return True
    return bool({"session", "tabs", "mini", "diffs", "terminal", "leader",
                 "animations", "highlights", "debug"}.intersection(data))


def _permission_rules(value, action, notes, source):
    """Convert one V1 permission value into a list of V2 rule objects."""
    action = PERMISSION_ACTION_RENAME.get(action, action)
    rules = []
    if isinstance(value, str):
        rules.append({"action": action, "resource": "*", "effect": value})
    elif isinstance(value, bool):
        rules.append({"action": action, "resource": "*",
                      "effect": "allow" if value else "deny"})
    elif isinstance(value, dict):
        for resource, effect in value.items():
            if isinstance(effect, dict):
                _note(notes, source,
                      f"nested rule for '{action}/{resource}' flattened")
                effect = effect.get("permission") or effect.get("level") or "ask"
            rules.append({"action": action, "resource": str(resource),
                          "effect": str(effect)})
    return rules


def _convert_permissions(data, notes):
    rules = []
    perm = data.pop("permission", None)
    if isinstance(perm, str):
        rules.append({"action": "*", "resource": "*", "effect": perm})
    elif isinstance(perm, dict):
        for action, value in perm.items():
            rules.extend(_permission_rules(value, action, notes, "permission"))
    elif perm is not None:
        _note(notes, "permission", "unrecognised value dropped")

    tools = data.pop("tools", None)
    if isinstance(tools, dict):
        for action, enabled in tools.items():
            rules.append({"action": PERMISSION_ACTION_RENAME.get(action, action),
                          "resource": "*",
                          "effect": "allow" if enabled else "deny"})
    elif tools is not None:
        _note(notes, "tools", "unrecognised value dropped")

    if rules:
        existing = data.get("permissions")
        data["permissions"] = (existing + rules) if isinstance(existing, list) else rules


def _join_model_variant(model, variant):
    if isinstance(model, str) and isinstance(variant, str) and variant and "#" not in model:
        return f"{model}#{variant}"
    return model


def _convert_agents(data, notes):
    agents = data.pop("agent", None)
    merged = data.setdefault("agents", {})
    if isinstance(agents, dict):
        for name, entry in agents.items():
            item = deepcopy(entry) if isinstance(entry, dict) else {}
            if not isinstance(entry, dict):
                _note(notes, f"agent.{name}", "non-object value dropped")
            if "prompt" in item:
                item["system"] = item.pop("prompt")
            if "disable" in item:
                item["disabled"] = item.pop("disable")
            if "maxSteps" in item:
                item["steps"] = item.pop("maxSteps")
            if "permission" in item:
                item["permissions"] = _permission_rules(
                    item.pop("permission"), "*", notes, f"agent.{name}.permission")
            if "variant" in item:
                item["model"] = _join_model_variant(
                    item.get("model"), item.pop("variant"))
            if "name" in item:
                _note(notes, f"agent.{name}.name", "ignored in V2; key is the agent ID")
                item.pop("name")
            merged.setdefault(name, {}).update(item)

    modes = data.pop("mode", None)
    if isinstance(modes, dict):
        for name, entry in modes.items():
            item = deepcopy(entry) if isinstance(entry, dict) else {}
            if isinstance(entry, dict):
                for v1, v2 in (("prompt", "system"), ("disable", "disabled"),
                               ("maxSteps", "steps")):
                    if v1 in item:
                        item[v2] = item.pop(v1)
                if "permission" in item:
                    item["permissions"] = _permission_rules(
                        item.pop("permission"), "*", notes, f"mode.{name}.permission")
            item.setdefault("mode", "primary")
            merged.setdefault(name, {}).update(item)
    elif modes is not None:
        _note(notes, "mode", "unrecognised value dropped")

    # small_model was the model of the built-in `title` agent.
    small = data.pop("small_model", None)
    if small:
        title = merged.setdefault("title", {})
        if isinstance(title, dict):
            title.setdefault("model", small)


def _convert_commands(data, notes):
    commands = data.pop("command", None)
    merged = data.setdefault("commands", {})
    if isinstance(commands, dict):
        for name, entry in commands.items():
            item = deepcopy(entry) if isinstance(entry, dict) else {}
            if "subtask" in item:
                item["subagent"] = item.pop("subtask")
            if "variant" in item:
                item["model"] = _join_model_variant(
                    item.get("model"), item.pop("variant"))
            merged.setdefault(name, {}).update(item)
    elif commands is not None:
        _note(notes, "command", "unrecognised value dropped")


def _convert_model(model, notes, source):
    item = deepcopy(model) if isinstance(model, dict) else {}
    if not isinstance(model, dict):
        _note(notes, source, "non-object model dropped")
        return None
    if "id" in item:
        item["modelID"] = item.pop("id")
    status = item.get("status")
    if status == "deprecated":
        item.pop("status")
        item["disabled"] = True
    if "options" in item:
        item["settings"] = item.pop("options")

    cost = item.get("cost")
    if isinstance(cost, dict):
        cost = deepcopy(cost)
        cache = {}
        for v1, v2 in (("cache_read", "read"), ("cache_write", "write")):
            if v1 in cost:
                cache[v2] = cost.pop(v1)
        if cache:
            cost["cache"] = cache
        item["cost"] = cost

    caps = item.setdefault("capabilities", {})
    if not isinstance(caps, dict):
        caps = item["capabilities"] = {}
    if "tool_call" in item:
        caps["tools"] = item.pop("tool_call")
    modalities = item.pop("modalities", None)
    if isinstance(modalities, dict):
        for k in ("input", "output"):
            if k in modalities:
                caps[k] = modalities[k]

    variants = item.get("variants")
    if isinstance(variants, dict):
        out = []
        for vid, val in variants.items():
            entry = {"id": vid}
            if isinstance(val, dict):
                if set(val) == {"disabled"}:
                    entry.update(val)
                else:
                    entry["settings"] = deepcopy(val)
            out.append(entry)
        item["variants"] = out

    for key in IGNORED_MODEL_FIELDS.intersection(item):
        _note(notes, f"{source}.{key}", "ignored by V2")
        item.pop(key)
    if isinstance(item.get("interleaved"), bool):
        _note(notes, f"{source}.interleaved", "V2 accepts only a string/object")
        item.pop("interleaved")
    return item


def _convert_providers(data, notes):
    providers = data.pop("provider", None)
    merged = data.setdefault("providers", {})
    if not isinstance(providers, dict):
        if providers is not None:
            _note(notes, "provider", "unrecognised value dropped")
        return

    for raw_id, cfg in providers.items():
        pid = PROVIDER_ID_RENAME.get(raw_id, raw_id)
        item = deepcopy(cfg) if isinstance(cfg, dict) else {}
        if not isinstance(cfg, dict):
            _note(notes, f"provider.{raw_id}", "non-object value dropped")
            continue

        npm = item.pop("npm", None)
        if npm:
            item["package"] = (npm if npm.startswith("aisdk:")
                               else "aisdk:" + npm if npm.startswith("@ai-sdk/") else npm)
        api = item.pop("api", None)
        options = item.pop("options", None)
        settings = {}
        if api:
            settings["baseURL"] = api
        if isinstance(options, dict):
            for key in SETTINGS_KEYS.intersection(options):
                settings[key] = options.pop(key)
            if "setCacheKey" in options:
                item.setdefault("compatibility", {})["supportsPromptCacheKey"] = options.pop("setCacheKey")
            if options:
                settings.update(options)
        if settings:
            item["settings"] = settings
        for key in ("id", "whitelist", "blacklist"):
            if key in item:
                _note(notes, f"provider.{raw_id}.{key}", "ignored by V2")
                item.pop(key)

        models = item.get("models")
        if isinstance(models, dict):
            converted = {}
            for mid, model in models.items():
                new = _convert_model(model, notes, f"provider.{raw_id}.models.{mid}")
                if new is not None:
                    converted[mid] = new
            item["models"] = converted
        merged.setdefault(pid, {}).update(item)


def _convert_mcp(data, notes):
    mcp = data.pop("mcp", None)
    if not isinstance(mcp, dict):
        if mcp is not None:
            _note(notes, "mcp", "unrecognised value dropped")
        return
    servers = mcp.get("servers")
    servers = deepcopy(servers) if isinstance(servers, dict) else {}
    out = {"servers": servers}

    exp = data.get("experimental")
    old_timeout = exp.get("mcp_timeout") if isinstance(exp, dict) else None
    if old_timeout:
        _note(notes, "experimental.mcp_timeout", "moved to mcp.timeout")

    for name, value in mcp.items():
        if name == "servers":
            continue
        if name == "timeout":
            if isinstance(value, dict):
                out["timeout"] = deepcopy(value)
            elif isinstance(value, int) and not isinstance(value, bool):
                out["timeout"] = {"catalog": value, "execution": value}
            continue
        if not isinstance(value, dict):
            _note(notes, f"mcp.{name}", "non-object entry dropped")
            continue
        server = deepcopy(value)
        if "enabled" in server:
            server["disabled"] = not server.pop("enabled")
        timeout = server.get("timeout")
        if isinstance(timeout, int) and not isinstance(timeout, bool):
            server["timeout"] = {"catalog": timeout, "execution": timeout}
        for v1, v2 in OAUTH_FIELD_RENAME.items():
            if v1 in server:
                server[v2] = server.pop(v1)
        if "type" not in server and any(k in server for k in ("enabled", "disabled")):
            _note(notes, f"mcp.{name}", "V1 enabled-only entry has no type; V2 may ignore it")
        servers.setdefault(name, {}).update(server)

    if isinstance(out.get("timeout"), dict):
        t = out["timeout"]
        for key in ("catalog", "execution"):
            if key not in t and isinstance(old_timeout, int):
                t[key] = old_timeout
    data["mcp"] = out


def _convert_compaction(data, notes):
    comp = data.pop("compaction", None)
    if not isinstance(comp, dict):
        if comp is not None:
            _note(notes, "compaction", "unrecognised value dropped")
        return
    out = deepcopy(comp)
    if "preserve_recent_tokens" in out:
        out.setdefault("keep", {})["tokens"] = out.pop("preserve_recent_tokens")
    if "reserved" in out:
        out["buffer"] = out.pop("reserved")
    for key in ("tail_turns", "prune"):
        if key in out:
            _note(notes, f"compaction.{key}", "ignored by V2")
            out.pop(key)
    for key, value in comp.items():
        if key not in ("preserve_recent_tokens", "reserved", "tail_turns", "prune"):
            out.setdefault(key, value)
    data["compaction"] = out


def _convert_experimental(data, notes):
    exp = data.get("experimental")
    if not isinstance(exp, dict):
        return
    for key in ("batch_tool", "openTelemetry", "primary_tools", "continue_loop_on_deny"):
        if key in exp:
            _note(notes, f"experimental.{key}", "ignored by V2")
            exp.pop(key)
    depth = data.pop("subagent_depth", None)
    if depth is not None:
        exp.setdefault("subagent_depth", depth)
    policies = exp.pop("policies", None)
    if isinstance(policies, list):
        current = data.get("policies")
        data["policies"] = (current + policies) if isinstance(current, list) else policies
        _note(notes, "experimental.policies", "moved to top-level policies")


def _convert_provider_filters(data, notes):
    policies = []
    enabled = data.pop("enabled_providers", None)
    disabled = data.pop("disabled_providers", None)
    if isinstance(enabled, list) and enabled:
        policies.append({"action": "provider.use", "resource": "*", "effect": "deny"})
        for name in enabled:
            policies.append({"action": "provider.use", "resource": str(name), "effect": "allow"})
        _note(notes, "enabled_providers", "converted to provider.use policies")
    elif enabled is not None:
        _note(notes, "enabled_providers", "ignored: expected a list")
    if isinstance(disabled, list):
        for name in disabled:
            policies.append({"action": "provider.use", "resource": str(name), "effect": "deny"})
        if disabled:
            _note(notes, "disabled_providers", "converted to provider.use policies")
    elif disabled is not None:
        _note(notes, "disabled_providers", "ignored: expected a list")
    if policies:
        current = data.get("policies")
        data["policies"] = (current + policies) if isinstance(current, list) else policies


def convert_opencode_v1_to_v2(data):
    """Return ``(v2_data, notes)`` for a V1 opencode.json object."""
    if not isinstance(data, dict):
        raise ValueError("config must be a JSON object")
    out = deepcopy(data)
    notes = []

    # Scalars / simple renames.
    update = out.pop("autoupdate", None)
    if update is not None:
        out["update"] = {False: "disable", True: "auto", "notify": "notify"}.get(
            update, "notify" if isinstance(update, str) else "disable")
    if "snapshot" in out:
        out["snapshots"] = out.pop("snapshot")
    if "attachment" in out:
        out["media"] = out.pop("attachment")
    if "reference" in out:
        out["references"] = out.pop("reference")
    if "plugin" in out and "plugins" not in out:
        out["plugins"] = out.pop("plugin")
    elif "plugin" in out:
        _note(notes, "plugin", "kept alongside plugins; remove the V1 key manually")
    skills = out.get("skills")
    if isinstance(skills, dict):
        merged = list(skills.get("paths") or []) + list(skills.get("urls") or [])
        out["skills"] = merged
    for key in ("logLevel", "server"):
        if key in out:
            _note(notes, key, "ignored by V2; use OPENCODE_LOG_LEVEL / service options")
            out.pop(key)

    _convert_permissions(out, notes)
    _convert_agents(out, notes)
    _convert_commands(out, notes)
    _convert_providers(out, notes)
    _convert_mcp(out, notes)
    _convert_compaction(out, notes)
    _convert_experimental(out, notes)
    _convert_provider_filters(out, notes)
    out.setdefault("$schema", CONFIG_V2_SCHEMA)
    return out, notes


def convert_tui_to_cli(data):
    """Return ``(cli_data, notes)`` for a V1 tui.json object."""
    if not isinstance(data, dict):
        raise ValueError("tui config must be a JSON object")
    out = deepcopy(data)
    notes = []

    theme = out.pop("theme", None)
    if isinstance(theme, str) and theme:
        out["theme"] = {"name": theme}
    elif isinstance(theme, dict):
        out["theme"] = theme

    legacy_plugins = out.pop("plugin", None)
    flags = out.pop("plugin_enabled", None)
    if legacy_plugins is not None or flags is not None:
        plugins = []
        for entry in legacy_plugins or []:
            if isinstance(entry, list) and len(entry) >= 2 and isinstance(entry[1], dict):
                plugins.append({"package": entry[0], "options": entry[1]})
            else:
                plugins.append(entry)
        if isinstance(flags, dict):
            disabled = {name for name, enabled in flags.items() if enabled is False}
            # Replace a disabled entry in place, then add directives for
            # built-ins that had no plugin entry of their own.
            plugins = [("-" + entry if isinstance(entry, str) and entry in disabled
                        else entry) for entry in plugins]
            present = {entry[1:] if isinstance(entry, str) and entry.startswith("-")
                       else (entry.get("package") if isinstance(entry, dict) else entry)
                       for entry in plugins}
            for name in sorted(disabled - present):
                plugins.append("-" + name)
        if plugins:
            existing = out.get("plugins")
            out["plugins"] = (list(existing) + plugins) if isinstance(existing, list) else plugins
        _note(notes, "plugin/plugin_enabled", "converted to V2 plugins directives")

    if "diff_style" in out:
        _note(notes, "diff_style", "no direct V2 equivalent; use diffs.view in the CLI tab")
        out.pop("diff_style")
    speed = out.pop("scroll_speed", None)
    accel = out.pop("scroll_acceleration", None)
    if speed is not None or isinstance(accel, dict):
        scroll = out.setdefault("scroll", {})
        if isinstance(scroll, dict):
            if speed is not None:
                scroll["speed"] = speed
            if isinstance(accel, dict) and "enabled" in accel:
                scroll["acceleration"] = accel["enabled"]
    timeout = out.pop("leader_timeout", None)
    if timeout is not None:
        out.setdefault("leader", {})["timeout"] = timeout

    attention = out.get("attention")
    if isinstance(attention, dict) and "enabled" in attention:
        _note(notes, "attention.enabled", "V2 has independent notification/sound switches")
        attention.pop("enabled")
    prompt = out.get("prompt")
    if isinstance(prompt, dict):
        for key in ("max_height", "max_width"):
            if key in prompt:
                _note(notes, f"prompt.{key}", "ignored by V2 cli.json")
                prompt.pop(key)
        if not prompt:
            out.pop("prompt")

    out.setdefault("$schema", CLI_V2_SCHEMA)
    return out, notes


def legacy_findings(data, kind="opencode"):
    """List ``(key, message)`` pairs for V1 fields still present in *data*."""
    if not isinstance(data, dict):
        return []
    findings = []
    if kind == "cli":
        keys = CLI_LEGACY_KEYS - CLI_V2_KEYS
        for key in sorted(keys.intersection(data)):
            findings.append((key, "V1 client field; migrate to cli.json V2 shape"))
        return findings

    for key in sorted(CONFIG_LEGACY_KEYS.intersection(data)):
        findings.append((key, "V1 field; OpenCode V2 accepts it but native V2 uses a new shape"))
    mcp = data.get("mcp")
    if isinstance(mcp, dict) and "servers" not in mcp:
        findings.append(("mcp", "V1 flat server map; V2 uses mcp.servers"))
    if isinstance(data.get("permission"), dict):
        findings.append(("permission", "V1 object; V2 uses an ordered permissions array"))
    return findings


def has_legacy(data, kind="opencode"):
    return bool(legacy_findings(data, kind))
