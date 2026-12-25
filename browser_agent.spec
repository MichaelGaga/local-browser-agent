# PyInstaller recipe for the exe. Run "Build EXE.bat" rather than this directly.
from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = [("assets/icon.png", "assets"), ("assets/icon.ico", "assets"), ("assets/chevron-down.png", "assets"), ("assets/tick.png", "assets"),
         ("assets/fonts", "assets/fonts")]
binaries = []
hiddenimports = ["tiktoken_ext.openai_public", "tiktoken_ext"]
datas += collect_data_files("fara")            # the agent's page scripts (.js)
for pkg in ("playwright", "markitdown", "magika"):
    d, b, h = collect_all(pkg)                 # Playwright's driver, page-to-text models
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["run.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "vllm", "torch"] + [f"PySide6.{m}" for m in (
        "Qt3DAnimation", "Qt3DCore", "Qt3DExtras", "Qt3DInput", "Qt3DLogic", "Qt3DRender",
        "QtBluetooth", "QtCharts", "QtDataVisualization", "QtGraphs", "QtMultimedia",
        "QtMultimediaWidgets", "QtNfc", "QtSensors", "QtSerialPort", "QtSql", "QtTest",
        "QtTextToSpeech", "QtDesigner", "QtHelp", "QtLocation", "QtRemoteObjects",
        "QtScxml", "QtSpatialAudio", "QtStateMachine", "QtUiTools", "QtHttpServer",
        "QtWebEngineCore", "QtWebEngineWidgets", "QtWebEngineQuick", "QtWebChannel")],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Local Browser Agent",
    icon="assets/icon.ico",
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Local Browser Agent")
