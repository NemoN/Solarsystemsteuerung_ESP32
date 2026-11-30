"""Optionaler Git-Updateprozess für einen systemd-Dienst."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "history-server"


def status_path(database_path):
    return Path(database_path).parent / "history-update.json"


def write_status(path, state, message):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        json.dump({"state": state, "message": message}, out)
        name = out.name
    os.replace(name, path)


class UpdateBusy(RuntimeError):
    pass


@contextmanager
def update_lock(database_path, inherited_fd=None):
    if inherited_fd is None:
        directory = Path(database_path).parent
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / "history-update.lock").open("a")
    else:
        handle = os.fdopen(inherited_fd, "a")
    with handle as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise UpdateBusy("Ein Update oder eine Prüfung läuft bereits.") from exc
        # Nur schließen: Bei Übergabe an den Kindprozess hält dessen Deskriptor die Sperre weiter.
        yield lock


def check_updates(database_path, *, root=ROOT):
    """Prüft den verfolgten Branch und liest nur Commits zum History-Server."""
    with update_lock(database_path):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        def git(*args):
            return subprocess.run(["git", *args], cwd=root, env=env, check=True,
                                  text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=30).stdout
        git("symbolic-ref", "--quiet", "--short", "HEAD")
        git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
        git("fetch", "--no-tags")
        ahead, behind = map(int, git("rev-list", "--left-right", "--count", "HEAD...@{upstream}").split())
        dirty = bool(git("status", "--porcelain", "--untracked-files=no").strip())
        raw = git("log", "--max-count=30", "--format=format:%H%x00%aI%x00%s%x00%b%x00", "HEAD..@{upstream}", "--", "history-server/")
        fields = raw.split("\0")
        changes = []
        for offset in range(0, len(fields) - 3, 4):
            sha, date, subject, body = fields[offset:offset + 4]
            changes.append({"id": sha.strip()[:12], "date": date, "title": subject[:300], "body": body.strip()[:4000]})
        return {"available": behind > 0, "behind": behind, "ahead": ahead, "dirty": dirty,
                "can_update": behind > 0 and ahead == 0 and not dirty, "changes": changes}


def run(database_path, inherited_fd=None):
    path = status_path(database_path)
    with update_lock(database_path, inherited_fd):
        try:
            def command(args):
                return subprocess.run(args, cwd=ROOT, check=True, text=True, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, timeout=300).stdout.strip()
            write_status(path, "running", "Git-Checkout wird geprüft …")
            if command(["git", "status", "--porcelain", "--untracked-files=no"]):
                raise RuntimeError("Der Git-Checkout enthält lokale Änderungen an versionierten Dateien.")
            branch = command(["git", "symbolic-ref", "--quiet", "--short", "HEAD"])
            if not branch:
                raise RuntimeError("Kein Git-Branch ausgecheckt.")
            command(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"])
            previous_revision = command(["git", "rev-parse", "HEAD"])
            write_status(path, "running", "Änderungen werden geladen …")
            command(["git", "pull", "--ff-only", "--no-rebase"])
            if command(["git", "rev-parse", "HEAD"]) == previous_revision:
                write_status(path, "idle", "Der Server ist bereits aktuell.")
                return
            write_status(path, "running", "Python-Abhängigkeiten werden installiert …")
            command([sys.executable, "-m", "pip", "install", "-r", str(SERVER / "requirements.txt")])
            # Der Status wird vor dem Neustart geschrieben, da systemd den Prozess beenden kann.
            write_status(path, "restarting", "Update installiert. Der Dienst wird neu gestartet.")
            command(["sudo", "-n", "/usr/bin/systemctl", "restart", "--no-block", "backload-history.service"])
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            detail = exc.stdout if isinstance(exc, subprocess.CalledProcessError) else str(exc)
            write_status(path, "error", "Update fehlgeschlagen: " + (detail or str(exc))[-1200:])


if __name__ == "__main__":
    run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None)
