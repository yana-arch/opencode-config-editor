# Overridden by build.py when generating a per-adapter single-file artifact
# (e.g. openclaude-config-editor.py sets this to "openclaude").
_BUILD_DEFAULT_ADAPTER = None


def main():
    """Main application entry point"""
    if not HAS_QT:
        detail = f": {_QT_IMPORT_ERROR}" if _QT_IMPORT_ERROR else ""
        sys.stderr.write(
            f"Error: PySide6 is required to launch the GUI{detail}\n"
            "Install or repair PySide6 (e.g. on Arch Linux run 'sudo pacman -Syu' "
            "to sync Qt6/shiboken6/pyside6, or 'pip install --user PySide6').\n"
        )
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)

    # Set application style
    app.setStyle("Fusion")

    # Set default font size
    settings = SettingsManager()
    font = QApplication.font()
    font.setPointSize(settings.get_font_size())
    QApplication.setFont(font)

    # Select the agent adapter: --adapter=<name> or CONFIG_EDITOR_ADAPTER env,
    # then the build-time default, else the first registered (opencode).
    adapter_name = None
    for arg in sys.argv[1:]:
        if arg.startswith("--adapter="):
            adapter_name = arg.split("=", 1)[1]
    adapter_name = adapter_name or os.environ.get("CONFIG_EDITOR_ADAPTER") or _BUILD_DEFAULT_ADAPTER
    adapter = get_adapter(adapter_name) if adapter_name else None

    # Create and show main window
    cwd = Path(os.getcwd())
    win = MainWindow(cwd, adapter=adapter)
    win.show()

    # Run application
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
