# oh-my-pi (omp) adapter registration + session hooks.

def _omp_scope_change_guarded(tab, combo):
    """Prompt before discarding unsaved edits when switching OMP config.yml scope."""
    win = tab.app
    new_scope = combo.currentData()
    cur = getattr(win, "omp_scope", "user")
    if new_scope == cur:
        return
    if getattr(win, "oc_form_dirty", False):
        act = _confirm_unsaved(win, f"switch to scope '{new_scope}'")
        if act == "cancel":
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(cur)))
            combo.blockSignals(False)
            return
        if act == "save":
            win._save()
    win.omp_scope = new_scope
    win.refresh_tabs()


def _omp_make_tabs(win):
    win.omp_scope = "user"
    win.omp_layered = None
    win.omp_schema = {}

    roles_tab = OmpModelRolesTab(win)
    providers_tab = OmpProvidersTab(win)
    settings_tab = OmpSettingsTab(win)
    mcp_tab = OmpMcpTab(win)
    raw_tab = OmpRawTab(win)

    win._agent_tabs = [roles_tab, providers_tab, settings_tab, mcp_tab, raw_tab]
    win._omp_roles_tab = roles_tab
    win._omp_providers_tab = providers_tab
    win._omp_settings_tab = settings_tab
    win._agent_mcp_tab = mcp_tab
    win._agent_raw_tab = raw_tab

    return [
        (roles_tab, "Model Roles", "omp_config"),
        (providers_tab, "Providers (models.yml)", "omp_models"),
        (settings_tab, "Settings (All)", "omp_config"),
        (mcp_tab, "MCP (mcp.json)", "omp_mcp"),
        (raw_tab, "Raw (per file)", None),
    ]


def _omp_initial_load(win):
    win.omp_scope = getattr(win, "omp_scope", "user")
    win.oc_form_dirty = False
    win.omp_layered = OmpLayeredConfig(win.cwd)
    win.omp_layered.load()
    if not getattr(win, "omp_schema", None):
        win.omp_schema = load_omp_schema(use_cli=True)
    win.refresh_tabs()


def _omp_refresh(win):
    for tab in getattr(win, "_agent_tabs", []):
        tab.refresh()


def _omp_save(win):
    layered = win.omp_layered
    if layered is None:
        return
    raw = win._agent_raw_tab
    if raw._modified and win.tabs.currentWidget() is raw:
        target, parsed = raw.parsed()
        if parsed is None:
            win.status_bar.showMessage("Raw YAML/JSON invalid — not saved")
            return
        if target == "models":
            ok, msg = layered.save_models(parsed)
        elif target == "user-mcp":
            ok, msg = layered.save_mcp("user", parsed)
        elif target == "project-mcp":
            ok, msg = layered.save_mcp("project", parsed)
        else:
            ok, msg = layered.save_scope(target, parsed)
        win.status_bar.showMessage(msg if ok else f"Save error: {msg}")
        if ok:
            win.oc_form_dirty = False
            raw._modified = False
        win.refresh_tabs()
        return

    results = []
    scope = win.omp_scope
    roles_tab = win._omp_roles_tab
    settings_tab = win._omp_settings_tab
    if roles_tab._dirty or settings_tab._dirty:
        scope_path = str(layered.scope_file(scope))
        if scope_path in layered.parse_errors:
            results.append((False, f"{scope_path} has invalid YAML — fix in Raw"))
        else:
            base = copy.deepcopy(layered.scope_data(scope))
            roles_tab.collect(base)
            settings_tab.collect(base)
            results.append(layered.save_scope(scope, base))

    prov_tab = win._omp_providers_tab
    if prov_tab._dirty:
        mpath = str(layered.models_file)
        if mpath in layered.parse_errors:
            results.append((False, f"{mpath} has invalid YAML — fix in Raw"))
        else:
            mdata = copy.deepcopy(layered.models_data)
            prov_tab.collect(mdata)
            results.append(layered.save_models(mdata))

    mcp_tab = win._agent_mcp_tab
    mcp_tab.commit_current()
    for mscope in sorted(mcp_tab.dirty_scopes()):
        mpath = str(layered.project_mcp_file if mscope == "project" else layered.user_mcp_file)
        if mpath in layered.parse_errors:
            results.append((False, f"{mpath} has invalid JSON — fix in Raw"))
        else:
            results.append(layered.save_mcp(mscope, mcp_tab.scope_doc(mscope)))

    if not results:
        win.status_bar.showMessage("No unsaved changes")
        return

    failures = [msg for ok, msg in results if not ok]
    if failures:
        win.status_bar.showMessage(f"Save error: {failures[0]}")
    else:
        win.oc_form_dirty = False
        win.status_bar.showMessage(results[-1][1])
    win.refresh_tabs()


OH_MY_PI_ADAPTER = register_adapter(AdapterSpec(
    name="oh-my-pi",
    app_title=APP_NAME_OMP,
    version=APP_VERSION,
    kinds=["omp_config", "omp_models", "omp_mcp"],
    known_keys={
        "omp_config": OMP_CONFIG_TOP_KEYS,
        "omp_models": OMP_MODELS_TOP_KEYS,
        "omp_mcp": OMP_MCP_TOP_KEYS,
    },
    raw_files=[("config.yml", "omp_config"), ("models.yml", "omp_models"), ("mcp.json", "omp_mcp")],
    targets_fn=_omp_targets,
    make_tabs_fn=_omp_make_tabs,
    capabilities={"layered", "omp"},
    initial_load_fn=_omp_initial_load,
    refresh_fn=_omp_refresh,
    save_fn=_omp_save,
))
