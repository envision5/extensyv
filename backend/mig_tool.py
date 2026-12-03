"""Dev helper: run Alembic in-process against a throwaway SQLite file. Usage: python mig_tool.py gen <rev> <message> | check"""
import os, sys, tempfile, pathlib
from alembic import command
from alembic.config import Config
root = pathlib.Path(__file__).resolve().parent
db = pathlib.Path(tempfile.gettempdir()) / f"extensyv_mig_tool_{os.getpid()}.db"
if db.exists():
    db.unlink()
url = "sqlite:///" + db.as_posix()
cfg = Config(str(root / "alembic.ini"))
cfg.set_main_option("script_location", str(root / "migrations"))
cfg.attributes["db_url"] = url
out = []
mode = sys.argv[1]
if mode == "gen":
    prev = sys.argv[2]
    command.upgrade(cfg, "head")
    command.revision(cfg, message=sys.argv[4], autogenerate=True, rev_id=sys.argv[3])
    out.append("generated")
else:
    command.upgrade(cfg, "head"); out.append("upgrade ok")
    try:
        command.check(cfg); out.append("check ok (no drift)")
    except Exception as e:
        out.append("check FAILED: " + str(e)[:600])
    command.downgrade(cfg, "base"); out.append("downgrade base ok")
    command.upgrade(cfg, "head"); out.append("re-upgrade ok")
pathlib.Path(os.environ["TEMP"], "mig_tool_result.txt").write_text("\n".join(out), encoding="utf-8")

