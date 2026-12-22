"""Install portable systemd user unit files. Activation is a separate command."""

from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = Path.home() / ".config/systemd/user"
target.mkdir(parents=True, exist_ok=True)
for unit in (root / "systemd").glob("job-hunter-*"):
    (target / unit.name).write_text(unit.read_text().replace("@PROJECT_ROOT@", str(root).replace("%", "%%")))
