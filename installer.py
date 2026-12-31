"""MemoRivet setup pilot: local-only memory and opt-in separate chat index."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import uuid
from pathlib import Path

# -I disables cwd/PYTHONPATH injection; import only our neighbouring core.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import memorivet as mr

MAX_FILE = 64 * 1024 * 1024
MAX_FILES = 10000
BLOCK_NAME = re.compile(r"(?i)(password|credential|secret|auth|token|private[_-]?key|\.env)")
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
EXTRA_SECRET = re.compile(r"(?i)(?:api[-_ ]?key|access[-_ ]?token|authorization|парол[ья]|токен|секрет)\s*[:=]\s*['\"]?\S{5,}")


def is_safe(path):
    try:
        # Reject reparse points, symbolic links and junctions in every component.
        for p in (path, *path.parents):
            st = p.lstat()
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & REPARSE:
                return False
        return True
    except OSError:
        return False


def defaults(home):
    roots = [home / "MemoRivet-import", home / ".codex" / "memories"]
    claude = home / ".claude"
    for parent, suffix in ((claude / "projects", "memory"), (claude / "agent-memory", "")):
        if parent.is_dir() and is_safe(parent):
            roots += [p / suffix for p in parent.iterdir() if p.is_dir() and is_safe(p)]
    return [p for p in roots if p.is_dir() and is_safe(p)]


def eligible(p, history):
    if BLOCK_NAME.search(p.name) or not is_safe(p) or not p.is_file():
        return False
    return (p.suffix.lower() in {".json", ".jsonl"} if history else
            p.suffix.lower() == ".md" or p.name.lower() == "notes.json")


def scan(roots, history=False):
    found = {}
    visited = 0
    for root in roots:
        root = Path(os.path.abspath(root))
        if not is_safe(root):
            raise ValueError(f"Missing or linked source: {root}")
        if root == Path(root.anchor) or root == Path.home():
            raise ValueError("Choose a dedicated memory/export folder, not a whole drive or home.")
        if root.is_file():
            candidates = [(root, root.parent)]
        else:
            candidates = []
            for folder, dirs, files in os.walk(root, followlinks=False):
                p = Path(folder)
                dirs[:] = [d for d in dirs if not BLOCK_NAME.search(d)
                           and not d.startswith(".") and is_safe(p/d)]
                visited += len(dirs) + len(files)
                if visited > MAX_FILES:
                    raise ValueError("Source too broad: choose a narrower folder.")
                candidates.extend((p/f, root) for f in files)
        for f, anchor in candidates:
            if eligible(f, history) and (not history or f.suffix.lower()==".jsonl"
                    or root.is_file() or f.name.lower().startswith("conversations")):
                key = os.path.normcase(str(f))
                found.setdefault(key, (f, anchor))
                if len(found) > MAX_FILES:
                    raise ValueError("Too many files.")
    return sorted(found.values(), key=lambda x: str(x[0]).casefold())


def read_file(p):
    if not is_safe(p) or not p.is_file():
        raise ValueError("Linked or missing file")
    before = p.stat()
    if before.st_size > MAX_FILE:
        raise ValueError("File exceeds 64 MiB limit")
    with p.open("rb") as f:
        raw = f.read(MAX_FILE + 1)
    after = p.stat()
    if len(raw) > MAX_FILE or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("Source changed during read")
    return raw.decode("utf-8-sig")


def suspect(value):
    return bool(mr.SECRET.search(value) or EXTRA_SECRET.search(value))


def text_parts(content):
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        if content.get("content_type") != "text":
            return ""
        return "\n".join(p for p in content.get("parts", []) if isinstance(p, str))
    if isinstance(content, list):
        return "\n".join(x.get("text", "") for x in content
                         if isinstance(x, dict) and x.get("type") in ("text", "input_text", "output_text")
                         and isinstance(x.get("text"), str))
    return ""


CONTROL = re.compile(r"(?im)^\s*<(?:system-reminder|environment_context|runtime_instructions|delivery_context|permissions instructions|user_instructions|developer_instructions)\b")


def visible(msg):
    if not isinstance(msg, dict):
        return False
    meta = msg.get("metadata") or {}
    return (isinstance(meta, dict) and not meta.get("is_visually_hidden_from_conversation")
            and not msg.get("isMeta") and not msg.get("isSidechain")
            and msg.get("channel") not in ("analysis", "system")
            and msg.get("recipient") in (None, "all"))


def history_records(raw, p):
    if p.suffix.lower() == ".json":
        conversations = json.loads(raw)
        if not isinstance(conversations, list):
            raise ValueError("Expected ChatGPT conversations.json export")
        for conv in conversations:
            if not isinstance(conv, dict) or not isinstance(conv.get("mapping"), dict):
                raise ValueError("Unsupported conversation export")
            title = str(conv.get("title") or "Conversation")[:120]
            for node in conv["mapping"].values():
                msg = node.get("message") if isinstance(node, dict) else None
                if not visible(msg):
                    continue
                author = msg.get("author") or {}
                role = author.get("role") if isinstance(author, dict) else None
                if role not in ("user", "assistant"):
                    continue
                body = text_parts(msg.get("content"))
                if body.strip() and not CONTROL.search(body):
                    yield title, role, body, str(msg.get("id") or "")
    else:
        for index, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                continue
            if row.get("type") in ("user", "assistant") and visible(row):
                msg = row.get("message")
            elif row.get("type") == "event_msg":
                event = row.get("payload")
                if not isinstance(event, dict) or event.get("type") not in ("user_message", "agent_message"):
                    continue
                msg = {"role": "user" if event["type"]=="user_message" else "assistant",
                       "content": event.get("message", "")}
            else:
                continue
            if not visible(msg) or msg.get("role") not in ("user", "assistant"):
                continue
            body = text_parts(msg.get("content"))
            if body.strip() and not CONTROL.search(body):
                yield p.stem[:120], msg["role"], body, str(row.get("uuid") or msg.get("id") or index)


def source_id(p, root):
    return hashlib.sha256(str(p).encode("utf-8")).hexdigest()[:16]


def safe_target(path):
    path = Path(os.path.abspath(path))
    # Missing paths are fine, but all existing ancestors must be ordinary directories.
    ancestor = path
    while not ancestor.exists():
        if ancestor.is_symlink() or ancestor == ancestor.parent:
            raise ValueError("Invalid destination")
        ancestor = ancestor.parent
    if not is_safe(ancestor):
        raise ValueError("Linked destination")
    return path


def records(p, root, history):
    raw = read_file(p)
    sid = source_id(p, root)
    project = ("chat-" if history else "memory-") + sid
    if history:
        for title, role, body, mid in history_records(raw, p):
            # Reject the full message before chunking; do not copy hidden/tool content.
            yield project, f"{role}: {title}", body, role, f"chat {sid} {mid[:100]}"
    elif p.name.lower() == "notes.json":
        obj = json.loads(raw)
        if not isinstance(obj, dict) or not isinstance(obj.get("notes"), list):
            raise ValueError("Unsupported notes.json")
        for note in obj["notes"]:
            if not isinstance(note, dict):
                raise ValueError("Invalid note")
            yield (note["project"], note["title"], note["body"], note.get("tags", ""),
                   note.get("source", "imported note"))
        # Explicit backup of original export retains revision history. The search
        # import does not modify or restore existing revision chains.
    else:
        yield project, p.stem[:140], raw, "imported-memory", f"memory file {p.name[:120]} [{sid}]"


def import_files(files, target, history=False):
    counts = dict(files=0, notes=0, duplicates=0, skipped=0, errors=0)
    with mr.db(safe_target(target)) as c:
        kind = "history" if history else "memory"
        c.execute("CREATE TABLE IF NOT EXISTS import_kind (kind TEXT PRIMARY KEY)")
        existing = c.execute("SELECT kind FROM import_kind").fetchall()
        wrong_kind = existing and (len(existing)!=1 or existing[0][0]!=kind)
        if wrong_kind or (history and not existing and c.execute("SELECT COUNT(*) FROM notes").fetchone()[0]):
            raise ValueError("Use a separate empty database for chat history.")
        c.execute("INSERT OR IGNORE INTO import_kind VALUES(?)",(kind,))
        for p, root in files:
            try:
                # A malformed file cannot leave a partial import in the database.
                c.execute("SAVEPOINT import_file")
                local = dict(notes=0, duplicates=0, skipped=0)
                for project, title, body, tags, source in records(p, root, history):
                    if not all(isinstance(v, str) for v in (project,title,body,tags,source)):
                        raise ValueError("Invalid text fields")
                    if suspect("\n".join((title,body,tags,source))):
                        local["skipped"] += 1
                        continue
                    if not body.strip():
                        continue
                    chunks = [body[i:i+5800] for i in range(0,len(body),5800)]
                    for number, chunk in enumerate(chunks, 1):
                        if not chunk.strip():
                            continue
                        label = title[:140] + (f" [{number}/{len(chunks)}]" if len(chunks)>1 else "")
                        result = mr.remember(c,project,label,chunk,tags[:200],source[:250])
                        local["duplicates" if result["duplicate"] else "notes"] += 1
                c.execute("RELEASE import_file")
                counts["files"] += 1
                for k,v in local.items():
                    counts[k] += v
            except (OSError, UnicodeError, ValueError, KeyError, TypeError):
                c.execute("ROLLBACK TO import_file")
                c.execute("RELEASE import_file")
                counts["errors"] += 1
                print(f"Skipped unreadable or unsupported file: {p.name}",file=sys.stderr)
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("SQLite integrity check failed")
    return counts


def install_core(directory):
    directory = safe_target(directory)
    pending = []
    for name in ("memorivet.py", "installer.py"):
        src = Path(__file__).resolve().with_name(name)
        dst = safe_target(directory / name)
        raw = src.read_bytes()
        if dst.exists():
            if not is_safe(dst) or dst.read_bytes() != raw:
                raise ValueError("Existing different application file; choose a fresh install directory")
        else:
            pending.append((dst,raw))
    directory.mkdir(parents=True, exist_ok=True)
    for dst,raw in pending:
        with dst.open("xb") as f:
            f.write(raw)
    print(f"Installed: {directory}")
    print(f'MCP command: "{sys.executable}" "{directory / "memorivet.py"}" mcp')


def main():
    parser = argparse.ArgumentParser(description="MemoRivet - local memory import")
    parser.add_argument("--lang", choices=["ru","en"], default="ru", help="Interface language")
    parser.add_argument("--source", action="append", type=Path,
                        help="Directory or memory/export file; repeat to choose sources")
    parser.add_argument("--mode", choices=["auto", "manual"], default="auto")
    parser.add_argument("--history", action="store_true", help="Separate chat export import; requires --source")
    parser.add_argument("--db", type=Path, help="Override destination database (for isolated test/explicit use)")
    parser.add_argument("--install-dir", type=Path, default=Path.home()/".memorivet"/"app")
    parser.add_argument("--no-install", action="store_true", help="Import only; do not install program files")
    parser.add_argument("--preview", action="store_true", help="Only list candidates, no content read")
    parser.add_argument("--apply", action="store_true", help="Explicit consent to import all selected sources")
    args = parser.parse_args()
    def tr(ru,en):
        return ru if args.lang=="ru" else en
    if sys.version_info < (3,12):
        parser.error("Python 3.12+ required")
    if len(sys.argv)==1 and sys.stdin.isatty():
        print(tr("1. Автоматический импорт памяти (по умолчанию)","1. Automatic memory import (default)"))
        print(tr("2. Выбор файлов памяти","2. Select memory files"))
        print(tr("3. Отдельный импорт истории чатов","3. Separate chat history import"))
        print(tr("4. Установить без импорта","4. Install without importing"))
        pick = input(tr("Режим [1/2/3/4], Enter = 1: ","Choose [1/2/3/4], Enter = 1: ")).strip() or "1"
        if pick not in ("1","2","3","4"):
            raise ValueError("Invalid mode")
        args.mode = "manual" if pick=="2" else "auto"
        args.history = pick=="3"
        if pick in ("1","2","3"):
            extra = input(tr("Папка памяти или экспорта (Enter = поиск локальной памяти): ","Memory/export folder (Enter = detect local memory folders): ")).strip()
            if extra:
                args.source = [Path(extra.strip('"'))]
    else:
        pick = ""
    if args.history and not args.source:
        parser.error("History requires explicit --source with local chat export.")
    roots = [] if pick=="4" else (args.source if args.source else defaults(Path.home()))
    files = scan(roots,args.history)
    print(tr(f"MemoRivet: найдено файлов — {len(files)}. Данные ещё не скопированы.",
             f"MemoRivet: {len(files)} candidate file(s). No data has been copied yet."))
    for i,(p,_) in enumerate(files,1):
        print(f"{i}: {p}")
    if args.preview:
        return 0
    if args.mode=="manual" and files:
        choice = input(tr("Номера через пробел (пустой ввод отменяет): ","Select numbers separated by spaces (empty cancels): ")).split()
        if not choice:
            return 0
        nums = list(dict.fromkeys(int(n) for n in choice))
        if not all(1 <= n <= len(files) for n in nums):
            raise ValueError("Invalid selection")
        files = [files[n-1] for n in nums]
    target = safe_target(args.db or (mr.DEFAULT_DB.with_name("history.sqlite3") if args.history else mr.DEFAULT_DB))
    # Never allow chat index to silently overwrite or mix with the normal memory.
    if args.history and target.resolve() == mr.DEFAULT_DB.resolve():
        parser.error("History must use a separate database.")
    print(tr(f"База: {target}; выбрано файлов: {len(files)}",f"Destination: {target}; selected files: {len(files)}"))
    print(tr("Локальная база без шифрования. Похожие на секреты записи пропускаются; фильтр не гарантирует обнаружение всех секретов.","Local plaintext storage. Sensitive-looking records are skipped; filtering is not exhaustive."))
    print(tr("Не подключайте конфиденциальную историю к облачной модели.","Do not connect sensitive history to a cloud model."))
    if not args.apply and input(tr("Введите IMPORT для продолжения, любой другой ввод отменяет: ","Type IMPORT to continue; anything else cancels: ")) != "IMPORT":
        return 0
    if not args.no_install:
        install_core(args.install_dir)
    if not files:
        return 0
    if target.exists():
        backup = target.with_name(target.stem+"-before-import-"+uuid.uuid4().hex+".sqlite3")
        with mr.db(target) as c:
            mr.backup(c,backup)
        print(f"Backup: {backup}")
    counts = import_files(files,target,args.history)
    print(json.dumps(counts,ensure_ascii=True))
    return 1 if counts["errors"] else 0


if __name__=="__main__":
    # Windows redirected streams can otherwise use an ANSI code page and fail
    # even just printing a Cyrillic source path. Keep the wire/console UTF-8.
    sys.stdout.reconfigure(encoding="utf-8",errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8",errors="backslashreplace")
    try:
        raise SystemExit(main())
    except (ValueError, OSError, EOFError, RuntimeError) as e:
        print(f"Import stopped: {type(e).__name__}",file=sys.stderr)
        raise SystemExit(2)
