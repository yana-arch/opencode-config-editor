# YAML helpers, dotted-key accessors, and omp schema loader.

def loads_yaml_doc(raw: str) -> dict:
    """Parse a YAML config document into a dict (empty text -> {})."""
    if not raw or not raw.strip():
        return {}
    if not HAS_YAML:
        raise OSError("PyYAML is required to read YAML files (install python-yaml / PyYAML)")
    data = yaml.safe_load(raw)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"YAML root must be a mapping, got {type(data).__name__}")
    return data


def dumps_yaml_doc(data: dict) -> str:
    """Serialize a dict cleanly to YAML preserving key insertion order."""
    if not HAS_YAML:
        raise OSError("PyYAML is required to write YAML files (install python-yaml / PyYAML)")
    if not data:
        return "{}\n"
    text = yaml.safe_dump(
        data,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=120,
    )
    return text if text.endswith("\n") else text + "\n"


def get_nested(data: dict, dotted_key: str, default=None):
    """Read a value from `data` via dotted path (e.g. 'theme.dark')."""
    cur = data
    for part in dotted_key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def set_nested(data: dict, dotted_key: str, value) -> None:
    """Set `dotted_key` inside `data`, creating intermediate dicts as needed."""
    parts = dotted_key.split(".")
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = cur[part] = {}
        cur = nxt
    cur[parts[-1]] = value


def pop_nested(data: dict, dotted_key: str) -> None:
    """Remove `dotted_key` and prune empty intermediate dicts created along it."""
    parts = dotted_key.split(".")
    trail = []
    cur = data
    for part in parts[:-1]:
        if not isinstance(cur, dict) or part not in cur:
            return
        trail.append((cur, part))
        cur = cur[part]
    if isinstance(cur, dict):
        cur.pop(parts[-1], None)
    for parent, key in reversed(trail):
        if isinstance(parent.get(key), dict) and not parent[key]:
            parent.pop(key, None)


def parse_omp_human_enums(text: str) -> dict:
    """Extract {key: [choice, ...]} from `omp config list` human output."""
    enums = {}
    for line in (text or "").splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*=.*\(([^()]+)\)\s*$", line)
        if m and "|" in m.group(2):
            choices = [c.strip() for c in m.group(2).split("|") if c.strip()]
            if choices:
                enums[m.group(1)] = choices
    return enums


def _merge_omp_schema(raw_json: dict, human_enums: dict) -> dict:
    """Normalize `omp config list --json` entries + parsed enum choices."""
    merged = {}
    for key, meta in (raw_json or {}).items():
        if not isinstance(meta, dict):
            continue
        entry = dict(meta)
        if entry.get("type") == "enum":
            choices = human_enums.get(key) or OMP_FALLBACK_ENUMS.get(key) or entry.get("enum")
            if isinstance(choices, list) and choices:
                entry["enum"] = list(choices)
        merged[key] = entry
    return merged


def load_omp_schema(use_cli: bool = True, cache_path=None) -> dict:
    """Load the OMP settings schema from `omp config list`, cache, or built-in fallback."""
    cache = Path(cache_path) if cache_path else OMP_SCHEMA_CACHE
    if use_cli:
        try:
            res_json = subprocess.run(
                ["omp", "config", "list", "--json"],
                capture_output=True, text=True, timeout=20,
            )
            if res_json.returncode == 0 and res_json.stdout.strip():
                raw_json = json.loads(res_json.stdout)
                if isinstance(raw_json, dict) and raw_json:
                    res_human = subprocess.run(
                        ["omp", "config", "list"],
                        capture_output=True, text=True, timeout=20,
                    )
                    enums = parse_omp_human_enums(res_human.stdout if res_human.returncode == 0 else "")
                    schema = _merge_omp_schema(raw_json, enums)
                    try:
                        cache.parent.mkdir(parents=True, exist_ok=True)
                        atomic_write_json(cache, json.dumps(schema, indent=2, ensure_ascii=False) + "\n")
                    except OSError:
                        pass
                    return schema
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass

    if cache.exists():
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached:
                return cached
        except (OSError, ValueError):
            pass

    return copy.deepcopy(OMP_BUILTIN_SCHEMA)
