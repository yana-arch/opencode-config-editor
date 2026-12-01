# oh-my-pi layered config model (global ~/.omp/agent, project .omp, profiles).

def resolve_omp_agent_dir(agent_dir=None, use_cli: bool = True) -> Path:
    """Resolve the OMP agent directory via explicit arg, env, CLI, or ~/.omp/agent."""
    if agent_dir:
        return Path(agent_dir).expanduser()
    for var in OMP_CONFIG_ENV:
        val = os.environ.get(var)
        if val:
            return Path(val).expanduser()
    if use_cli:
        try:
            res = subprocess.run(["omp", "config", "path"], capture_output=True, text=True, timeout=10)
            p = res.stdout.strip()
            if res.returncode == 0 and p:
                return Path(p).expanduser()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return Path.home() / ".omp" / "agent"


class OmpLayeredConfig:
    """oh-my-pi config across global config.yml, project .omp/config.yml,
    named profiles, models.yml, and user/project mcp.json."""

    def __init__(self, cwd, agent_dir=None, profiles_dir=None, use_cli: bool = True):
        self.cwd = Path(cwd)
        self.agent_dir = resolve_omp_agent_dir(agent_dir, use_cli=use_cli)
        self.profiles_dir = (
            Path(profiles_dir).expanduser() if profiles_dir
            else Path.home() / ".omp" / "profiles"
        )
        self.user_config_file = self.agent_dir / "config.yml"
        self.project_config_file = self.cwd / ".omp" / "config.yml"
        self.models_file = self.agent_dir / "models.yml"
        self.models_db_file = self.agent_dir / "models.db"
        self.user_mcp_file = self.agent_dir / "mcp.json"
        dot_mcp = self.cwd / ".omp" / "mcp.json"
        root_mcp = self.cwd / ".mcp.json"
        self.project_mcp_file = dot_mcp if (dot_mcp.exists() and not root_mcp.exists()) else root_mcp

        self.user_data = {}
        self.project_data = {}
        self.models_data = {}
        self.user_mcp_data = {}
        self.project_mcp_data = {}
        self.profiles = {}          # profile_name -> (Path, dict)
        self.parse_errors = {}      # str(path) -> error text

    def _read_yaml(self, path: Path) -> dict:
        if not path.exists():
            return {}
        try:
            return loads_yaml_doc(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            self.parse_errors[str(path)] = str(e)
            return {}
        except Exception as e:
            self.parse_errors[str(path)] = f"invalid YAML: {e}"
            return {}

    def _read_json(self, path: Path) -> dict:
        if not path.exists():
            return {}
        try:
            data = loads_jsonc(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                self.parse_errors[str(path)] = f"JSON root must be an object, got {type(data).__name__}"
                return {}
            return data
        except (OSError, ValueError, json.JSONDecodeError) as e:
            self.parse_errors[str(path)] = str(e)
            return {}

    def _discover_profile_files(self) -> Dict[str, Path]:
        found = {}
        try:
            if self.profiles_dir.is_dir():
                for child in sorted(self.profiles_dir.iterdir()):
                    cfg = child / "agent" / "config.yml"
                    if child.is_dir() and cfg.exists():
                        found[child.name] = cfg
        except OSError:
            pass
        return found

    def load(self) -> bool:
        self.parse_errors = {}
        self.user_data = self._read_yaml(self.user_config_file)
        self.project_data = self._read_yaml(self.project_config_file)
        self.models_data = self._read_yaml(self.models_file)
        self.user_mcp_data = self._read_json(self.user_mcp_file)
        self.project_mcp_data = self._read_json(self.project_mcp_file)
        self.profiles = {
            name: (path, self._read_yaml(path))
            for name, path in self._discover_profile_files().items()
        }
        return True

    def scope_names(self) -> List[str]:
        """Available config.yml scopes: 'user', 'project', plus 'profile:<name>'."""
        return ["user", "project"] + [f"profile:{n}" for n in sorted(self.profiles)]

    def scope_file(self, scope: str) -> Path:
        if scope == "project":
            return self.project_config_file
        if scope.startswith("profile:"):
            pname = scope.split(":", 1)[1]
            if pname in self.profiles:
                return self.profiles[pname][0]
            return self.profiles_dir / pname / "agent" / "config.yml"
        return self.user_config_file

    def scope_data(self, scope: str) -> dict:
        if scope == "project":
            return self.project_data
        if scope.startswith("profile:"):
            pname = scope.split(":", 1)[1]
            return self.profiles.get(pname, (None, {}))[1]
        return self.user_data

    def effective_config(self, scope: str = "user") -> dict:
        """Merged effective config (user -> project, or user -> profile)."""
        if scope == "project":
            return merge_layers([self.user_data, self.project_data])
        if scope.startswith("profile:"):
            return merge_layers([self.user_data, self.scope_data(scope)])
        return dict(self.user_data)

    @staticmethod
    def _backup_file(path: Path) -> None:
        """Create a timestamped backup before overwriting an existing OMP file."""
        try:
            if path.exists():
                bdir = USER_CONFIG_DIR / "backups"
                bdir.mkdir(parents=True, exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d-%H%M%S")
                shutil.copy2(path, bdir / f"{path.name}.bak-{ts}")
        except OSError:
            pass

    def _save_yaml(self, path: Path, data: dict, on_ok=None) -> Tuple[bool, str]:
        if not isinstance(data, dict):
            return False, "YAML root must be a mapping."
        try:
            text = dumps_yaml_doc(data)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._backup_file(path)
            atomic_write_json(path, text)
            self.parse_errors.pop(str(path), None)
            if on_ok:
                on_ok()
            return True, f"Saved to {path}"
        except (OSError, ValueError) as e:
            return False, f"Save error: {e}"

    def _save_json(self, path: Path, data: dict, on_ok=None) -> Tuple[bool, str]:
        if not isinstance(data, dict):
            return False, "Root must be a JSON object."
        try:
            text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
            path.parent.mkdir(parents=True, exist_ok=True)
            self._backup_file(path)
            atomic_write_json(path, text)
            self.parse_errors.pop(str(path), None)
            if on_ok:
                on_ok()
            return True, f"Saved to {path}"
        except (OSError, TypeError, ValueError) as e:
            return False, f"Save error: {e}"

    def save_scope(self, scope: str, data: dict) -> Tuple[bool, str]:
        path = self.scope_file(scope)
        if scope == "project":
            return self._save_yaml(path, data, lambda: setattr(self, "project_data", data))
        if scope.startswith("profile:"):
            pname = scope.split(":", 1)[1]
            return self._save_yaml(path, data, lambda: self.profiles.__setitem__(pname, (path, data)))
        return self._save_yaml(path, data, lambda: setattr(self, "user_data", data))

    def save_models(self, data: dict) -> Tuple[bool, str]:
        ok, msg = self._save_yaml(self.models_file, data, lambda: setattr(self, "models_data", data))
        if ok:
            provs = data.get("providers") if isinstance(data.get("providers"), dict) else {}
            if provs:
                try:
                    ProviderTrashStore().prune(self.models_file, set(provs))
                except Exception:
                    pass
        return ok, msg

    def save_mcp(self, scope: str, data: dict) -> Tuple[bool, str]:
        if scope == "project":
            return self._save_json(self.project_mcp_file, data, lambda: setattr(self, "project_mcp_data", data))
        return self._save_json(self.user_mcp_file, data, lambda: setattr(self, "user_mcp_data", data))

    def model_choices(self) -> List[str]:
        """Return `provider/modelId` strings known from models.yml for role pickers."""
        choices = []
        provs = self.models_data.get("providers") if isinstance(self.models_data, dict) else None
        if not isinstance(provs, dict):
            return choices
        for pname, pcfg in sorted(provs.items()):
            models = pcfg.get("models") if isinstance(pcfg, dict) else None
            if isinstance(models, list):
                for m in models:
                    if isinstance(m, dict) and m.get("id"):
                        choices.append(f"{pname}/{m['id']}")
        return choices


def _omp_targets(cwd, agent_dir=None):
    """Return [(label, Path, kind)] for OMP config targets."""
    cf = OmpLayeredConfig(cwd, agent_dir=agent_dir, use_cli=False)
    return [
        ("Global config.yml", cf.user_config_file, "omp_config"),
        ("Project .omp/config.yml", cf.project_config_file, "omp_config"),
        ("Custom models.yml", cf.models_file, "omp_models"),
        ("Global mcp.json", cf.user_mcp_file, "omp_mcp"),
        ("Project .mcp.json", cf.project_mcp_file, "omp_mcp"),
    ]


def omp_yaml_findings(data, target_kind: str) -> Tuple[List[str], List[str]]:
    """Advisory validation for OMP YAML/JSON documents."""
    errors, warnings = [], []
    if not isinstance(data, dict):
        return ["Root must be a mapping/object"], []
    if target_kind == "omp_models":
        provs = data.get("providers")
        if provs is not None and not isinstance(provs, dict):
            errors.append("'providers' must be a mapping of {name: provider}")
        elif isinstance(provs, dict):
            for pname, pcfg in provs.items():
                if not isinstance(pcfg, dict):
                    errors.append(f"providers.{pname} must be an object")
                elif "models" in pcfg and not isinstance(pcfg["models"], list):
                    errors.append(f"providers.{pname}.models must be a list")
    elif target_kind == "omp_mcp":
        srvs = data.get("mcpServers")
        if srvs is not None and not isinstance(srvs, dict):
            errors.append("'mcpServers' must be an object")
        dis = data.get("disabledServers")
        if dis is not None and not isinstance(dis, list):
            errors.append("'disabledServers' must be a list")
    return errors, warnings
