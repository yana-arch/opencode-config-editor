# Pure-Python OMP (oh-my-pi) model catalog index and lossless role-model helpers.


def split_role_model(raw: str) -> Tuple[str, str]:
    """Split `provider/model[:thinking]` into `(base_model, thinking)`.

    Only splits a trailing `:suffix` when `suffix` is a known OMP thinking or
    tier suffix (e.g. `:auto`, `:low`, `:high`, `:free`), so model IDs that
    legitimately contain colons (like `ollama/qwen3:8b`) remain intact.
    """
    text = (raw or "").strip()
    if not text or ":" not in text:
        return text, ""
    base, _, suffix = text.rpartition(":")
    if base and suffix in OMP_ROLE_THINKING_SUFFIXES:
        return base, suffix
    return text, ""


def join_role_model(base_model: str, thinking: str = "") -> str:
    """Combine `base_model` and optional `:thinking` suffix without duplicating."""
    base = (base_model or "").strip()
    if not base:
        return ""
    clean_base, existing = split_role_model(base)
    lvl = (thinking or "").strip()
    if lvl:
        return f"{clean_base}:{lvl}"
    if existing and base == f"{clean_base}:{existing}":
        return clean_base
    return base


@dataclass
class OmpModelEntry:
    full_id: str
    provider: str
    model_id: str
    name: str = ""
    source: str = "cached"      # "custom" | "cached" | "web"
    reasoning: bool = False
    vision: bool = False
    context_window: int = 0
    max_tokens: int = 0
    cost_input: Optional[float] = None
    cost_output: Optional[float] = None
    is_free: bool = False


def _float_or_none(val) -> Optional[float]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return None


def _entry_from_dict(provider: str, m: dict, source: str) -> Optional[OmpModelEntry]:
    mid = str(m.get("id") or "").strip()
    if not mid:
        return None
    prov = str(m.get("provider") or provider).strip() or provider
    full_id = mid if mid.startswith(f"{prov}/") else f"{prov}/{mid}"
    inp = m.get("input") if isinstance(m.get("input"), list) else []
    vision = any(str(x).lower() == "image" for x in inp)
    cost = m.get("cost") if isinstance(m.get("cost"), dict) else {}
    cin = _float_or_none(cost.get("input"))
    cout = _float_or_none(cost.get("output"))
    is_free = (
        full_id.endswith(":free")
        or (cin is not None and cin == 0.0 and (cout is None or cout == 0.0))
    )
    ctx = m.get("contextWindow")
    mx = m.get("maxTokens")
    return OmpModelEntry(
        full_id=full_id,
        provider=prov,
        model_id=mid,
        name=str(m.get("name") or ""),
        source=source,
        reasoning=bool(m.get("reasoning", False)),
        vision=vision,
        context_window=int(ctx) if isinstance(ctx, (int, float)) and ctx > 0 else 0,
        max_tokens=int(mx) if isinstance(mx, (int, float)) and mx > 0 else 0,
        cost_input=cin,
        cost_output=cout,
        is_free=is_free,
    )


def load_models_db_entries(db_path: Path) -> List[OmpModelEntry]:
    """Read cached OMP models from models.db in strict SQLite read-only mode."""
    path = Path(db_path)
    if not path.is_file():
        return []
    out: List[OmpModelEntry] = []
    conn = None
    try:
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
        rows = conn.execute("SELECT provider_id, models FROM model_cache").fetchall()
        for pid, models_json in rows:
            if not models_json:
                continue
            fallback_prov = str(pid or "").split(":", 1)[0].strip()
            arr = json.loads(models_json)
            if not isinstance(arr, list):
                continue
            for m in arr:
                if isinstance(m, dict):
                    entry = _entry_from_dict(fallback_prov, m, "cached")
                    if entry is not None:
                        out.append(entry)
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    return out


_SOURCE_ORDER = {"custom": 0, "web": 1, "cached": 2}


class OmpModelIndex:
    """Unified searchable/filterable index of OMP models across models.yml,
    models.db, and web/* providers. Precedence: custom > web > cached."""

    def __init__(self):
        self.entries: List[OmpModelEntry] = []

    def rebuild(self, models_data=None, db_path: Optional[Path] = None,
                extra_web_ids=()) -> None:
        by_key: Dict[str, OmpModelEntry] = {}

        # 1. Custom models from models.yml (highest priority)
        provs = models_data.get("providers") if isinstance(models_data, dict) else None
        if isinstance(provs, dict):
            for pname, pcfg in provs.items():
                models = pcfg.get("models") if isinstance(pcfg, dict) else None
                if not isinstance(models, list):
                    continue
                for m in models:
                    if isinstance(m, dict):
                        e = _entry_from_dict(str(pname), m, "custom")
                        if e is not None:
                            by_key.setdefault(e.full_id, e)

        # 2. Built-in & config-referenced web/* providers
        for wid in list(OMP_WEB_PROVIDERS) + list(extra_web_ids or ()):
            s = str(wid or "").strip()
            if s.startswith("web/") and s not in by_key:
                _, _, tail = s.partition("/")
                by_key[s] = OmpModelEntry(
                    full_id=s, provider="web", model_id=tail,
                    name=f"Web ({tail})", source="web",
                )

        # 3. Cached models from ~/.omp/agent/models.db
        if db_path is not None:
            for e in load_models_db_entries(db_path):
                by_key.setdefault(e.full_id, e)

        self.entries = sorted(
            by_key.values(),
            key=lambda e: (_SOURCE_ORDER.get(e.source, 9), e.provider.lower(), e.model_id.lower()),
        )

    def providers(self) -> List[str]:
        return sorted({e.provider for e in self.entries}, key=str.lower)

    def filter(
        self,
        query: str = "",
        provider: str = "",
        source: str = "",
        reasoning_only: bool = False,
        vision_only: bool = False,
        free_only: bool = False,
        role_hint: str = "",
    ) -> List[OmpModelEntry]:
        tokens = [t for t in (query or "").lower().split() if t]
        role = (role_hint or "").lower().strip()

        out: List[OmpModelEntry] = []
        for e in self.entries:
            if provider and e.provider != provider:
                continue
            if source and e.source != source:
                continue
            if reasoning_only and not e.reasoning:
                continue
            if vision_only and not e.vision:
                continue
            if free_only and not e.is_free:
                continue
            if role == "vision" and not e.vision:
                continue
            if role == "web" and e.source != "web":
                continue
            if role in ("plan", "advisor", "slow", "judge") and not e.reasoning:
                continue
            if tokens:
                hay = f"{e.full_id} {e.name}".lower()
                if not all(tok in hay for tok in tokens):
                    continue
            out.append(e)

        if role in ("tiny", "smol"):
            out.sort(key=lambda e: (
                0 if e.is_free else 1,
                e.cost_input if e.cost_input is not None else 9999.0,
                _SOURCE_ORDER.get(e.source, 9),
                e.full_id.lower(),
            ))
        return out
