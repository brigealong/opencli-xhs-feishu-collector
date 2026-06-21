#!/usr/bin/env python3
"""Upsert XHS post-publish content archive rows into a Feishu content table.

Portable variant: all environment-specific values (Feishu base token, lark-cli
profile, target table id, field names, proxy behaviour) come from a config file
instead of being hardcoded. The script refuses to write until the config is
present and filled in. See config/feishu.config.example.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = SKILL_ROOT / "config" / "feishu.config.json"

# Logical field -> default Bitable column name. Overridable via config.field_names.
DEFAULT_FIELD_NAMES = {
    "record_key": "记录键",
    "note_id": "noteId",
    "note_url": "笔记链接",
    "title": "正文标题",
    "body": "正文内容",
    "keywords": "关键词",
    "cover_ocr": "封面OCR文字",
    "format": "体裁",
    "hot_comments": "热门评论",
    "captured_at": "采集时间",
    "cover_attachment": "封面图",
}

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "content_json",
        type=Path,
        nargs="?",
        help="content capture JSON: one note, {'notes': [...]}, or a list (omit with --show-fields)",
    )
    parser.add_argument("--apply", action="store_true", help="write to Feishu; default is dry-run")
    parser.add_argument(
        "--show-fields",
        action="store_true",
        help="print the target table's real columns + the logical->column mapping, then exit (to align field_names)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ.get("XHS_FEISHU_CONFIG", DEFAULT_CONFIG_PATH)),
        help="path to feishu.config.json (default: skill config/feishu.config.json or $XHS_FEISHU_CONFIG)",
    )
    # Optional overrides; when omitted, values come from the config file.
    parser.add_argument("--base-token", default=None)
    parser.add_argument("--table-id", default=None)
    parser.add_argument("--profile", default=None)
    parser.add_argument("--as", dest="identity", default=None, choices=["user", "bot", "tenant"])
    parser.add_argument("--key-prefix", default="note-content")
    parser.add_argument("--captured-at", default=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return parser.parse_args()


def is_placeholder(value: Any) -> bool:
    return value in (None, "") or (isinstance(value, str) and value.strip().startswith("<"))


def load_config(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(
            f"config not found: {path}\n"
            "Copy config/feishu.config.example.json to config/feishu.config.json "
            "and fill in your own values before using this skill."
        )
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"config is not valid JSON: {path}: {exc}")
    if not isinstance(cfg, dict):
        raise SystemExit(f"config must be a JSON object: {path}")
    cfg["field_names"] = {**DEFAULT_FIELD_NAMES, **(cfg.get("field_names") or {})}
    return cfg


def resolve_settings(args: argparse.Namespace, cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "base_token": args.base_token or cfg.get("base_token"),
        "profile": args.profile or cfg.get("profile"),
        "table_id": args.table_id or cfg.get("content_table_id"),
        "identity": args.identity or cfg.get("default_identity") or "user",
        "no_proxy": bool(cfg.get("lark_cli_no_proxy", True)),
        "fields": cfg["field_names"],
    }


def require_settings_filled(settings: dict[str, Any], config_path: Path) -> None:
    label = {"base_token": "base_token", "profile": "profile", "table_id": "content_table_id"}
    missing = [label[key] for key in ("base_token", "profile", "table_id") if is_placeholder(settings[key])]
    if missing:
        raise SystemExit(
            "config has unfilled required values: "
            + ", ".join(missing)
            + f"\nEdit {config_path} and replace the <...> placeholders before running with --apply."
        )


def as_list(value: Any) -> list[Any]:
    if value in (None, ""):
        return []
    return value if isinstance(value, list) else [value]


def text(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, list):
        return "\n".join(str(item) for item in value if item not in (None, ""))
    return str(value)


def comments_text(value: Any) -> str:
    lines: list[str] = []
    for item in as_list(value):
        if isinstance(item, dict):
            author = item.get("author") or item.get("nickname") or ""
            body = item.get("text") or item.get("content") or ""
            likes = item.get("likes") or item.get("like_count") or ""
            suffix = f" ({likes}赞)" if likes not in ("", None) else ""
            lines.append(f"{author}: {body}{suffix}".strip(": "))
        else:
            lines.append(str(item))
    return "\n".join(line for line in lines if line)


def load_notes(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("notes"), list):
        notes = payload["notes"]
    elif isinstance(payload, list):
        notes = payload
    elif isinstance(payload, dict):
        notes = [payload]
    else:
        raise SystemExit("content JSON must be an object, list, or {'notes': [...]}")
    if not all(isinstance(note, dict) for note in notes):
        raise SystemExit("each note must be a JSON object")
    return notes


def attachment_paths(note: dict[str, Any], fields: dict[str, str]) -> dict[str, list[Path]]:
    field = fields["cover_attachment"]
    cover = note.get("cover_image_path") or note.get("cover_path") or note.get(field)
    return {field: [Path(str(path)) for path in as_list(cover)]} if cover else {}


def validate_files(plans: list[dict[str, Any]]) -> None:
    missing: list[str] = []
    for plan in plans:
        for paths in plan["attachments"].values():
            missing.extend(str(path) for path in paths if not path.is_file())
    if missing:
        raise SystemExit("missing attachment files: " + ", ".join(missing))


def build_plan(notes: list[dict[str, Any]], args: argparse.Namespace, settings: dict[str, Any]) -> list[dict[str, Any]]:
    fields = settings["fields"]
    plans: list[dict[str, Any]] = []
    seen: set[str] = set()
    for note in notes:
        note_id = text(note.get("noteId") or note.get("note_id"))
        if not note_id:
            raise SystemExit("each note requires noteId")
        key = f"{args.key_prefix}/{note_id}"
        if key in seen:
            raise SystemExit(f"duplicate noteId in input: {note_id}")
        seen.add(key)
        record = {
            fields["record_key"]: key,
            fields["note_id"]: note_id,
            fields["note_url"]: text(note.get("note_url") or note.get("url") or note.get("笔记链接")),
            fields["title"]: text(note.get("title") or note.get("正文标题")),
            fields["body"]: text(note.get("body") or note.get("content") or note.get("正文内容")),
            fields["keywords"]: text(note.get("keywords") or note.get("tags") or note.get("关键词")),
            fields["cover_ocr"]: text(note.get("cover_ocr_text") or note.get("封面OCR文字")),
            fields["format"]: text(note.get("format") or note.get("type") or note.get("体裁")),
            fields["hot_comments"]: comments_text(note.get("hot_comments") or note.get("comments") or note.get("热门评论")),
            fields["captured_at"]: text(note.get("captured_at") or note.get("采集时间") or args.captured_at),
        }
        plans.append(
            {
                "key": key,
                "record": {name: value for name, value in record.items() if value != ""},
                "attachments": attachment_paths(note, fields),
            }
        )
    validate_files(plans)
    return plans


def run_lark(args: list[str], *, settings: dict[str, Any], cwd: Path | None = None) -> str:
    env = {**os.environ}
    if settings["no_proxy"]:
        env["LARK_CLI_NO_PROXY"] = "1"
    # Resolve the full path so a Windows .cmd/.exe shim is found; CreateProcess can't run
    # a bare "lark-cli" that is really lark-cli.cmd. .cmd/.bat shims still need the shell.
    exe = shutil.which("lark-cli") or "lark-cli"
    use_shell = os.name == "nt" and exe.lower().endswith((".cmd", ".bat"))
    cmd = [exe, "--profile", settings["profile"], *args, "--as", settings["identity"]]
    proc = subprocess.run(
        cmd, text=True, capture_output=True, check=False, env=env, timeout=120, cwd=cwd, shell=use_shell
    )
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        sys.stderr.write(proc.stdout)
        raise SystemExit(proc.returncode)
    return proc.stdout


def show_fields(settings: dict[str, Any]) -> None:
    """Print the live table columns and the logical->column mapping so an agent can align field_names."""
    out = run_lark(
        ["base", "+field-list", "--base-token", settings["base_token"], "--table-id", settings["table_id"]],
        settings=settings,
    )
    print("# Real columns in your table (lark-cli field-list):")
    print(out.rstrip())
    print("\n# This skill's logical field -> column name it will write to (override in config.field_names):")
    for logical, column in settings["fields"].items():
        print(f"  {logical:18} -> {column}")
    print(
        "\n# For any column above that does NOT appear in your table, edit field_names in the config\n"
        "# to map that logical field to your real column name. record_key ('记录键' by default) MUST\n"
        "# exist in the table — it is used for upsert dedup and write-back verification."
    )


def existing_records(settings: dict[str, Any]) -> dict[str, str]:
    # ponytail: 200 is lark-cli's max page size; one page is enough for the first content table.
    # Add pagination (--offset / page-token) once a table holds more than 200 archived notes.
    output = run_lark(
        [
            "base",
            "+record-list",
            "--base-token",
            settings["base_token"],
            "--table-id",
            settings["table_id"],
            "--field-id",
            settings["fields"]["record_key"],
            "--limit",
            "200",
        ],
        settings=settings,
    )
    existing: dict[str, str] = {}
    for line in output.splitlines():
        if not line.strip().startswith("| rec"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 2:
            existing[cells[1]] = cells[0]
    return existing


def upsert_record(record: dict[str, Any], record_id: str | None, settings: dict[str, Any]) -> str:
    cmd = [
        "base",
        "+record-upsert",
        "--base-token",
        settings["base_token"],
        "--table-id",
        settings["table_id"],
        "--json",
        json.dumps(record, ensure_ascii=False),
    ]
    if record_id:
        cmd.extend(["--record-id", record_id])
    payload = json.loads(run_lark(cmd, settings=settings))
    ids = payload.get("data", {}).get("record", {}).get("record_id_list", [])
    return ids[0] if ids else record_id or ""


def upload_attachments(record_id: str, attachments: dict[str, list[Path]], settings: dict[str, Any]) -> list[dict[str, str]]:
    uploaded: list[dict[str, str]] = []
    for field, paths in attachments.items():
        for path in paths:
            path = path.resolve()
            run_lark(
                [
                    "base",
                    "+record-upload-attachment",
                    "--base-token",
                    settings["base_token"],
                    "--table-id",
                    settings["table_id"],
                    "--record-id",
                    record_id,
                    "--field-id",
                    field,
                    "--file",
                    path.name,
                    "--name",
                    path.name,
                ],
                settings=settings,
                cwd=path.parent,
            )
            uploaded.append({"record_id": record_id, "field": field, "file": str(path)})
    return uploaded


def verify_readback(keys: list[str], settings: dict[str, Any]) -> None:
    output = run_lark(
        [
            "base",
            "+record-list",
            "--base-token",
            settings["base_token"],
            "--table-id",
            settings["table_id"],
            "--field-id",
            settings["fields"]["record_key"],
            "--limit",
            "200",
        ],
        settings=settings,
    )
    missing = [key for key in keys if key not in output]
    if missing:
        raise SystemExit(f"readback missing keys: {missing}")


def main() -> int:
    args = parse_args()
    cfg = load_config(args.config)
    settings = resolve_settings(args, cfg)
    if args.show_fields:
        require_settings_filled(settings, args.config)
        show_fields(settings)
        return 0
    if args.content_json is None:
        raise SystemExit("content_json is required (or pass --show-fields to inspect the table columns)")
    plans = build_plan(load_notes(args.content_json), args, settings)
    if not args.apply:
        print(
            json.dumps(
                {
                    "config": str(args.config),
                    "rows": [plan["record"] for plan in plans],
                    "attachment_plan": [
                        {
                            "key": plan["key"],
                            "attachments": {
                                field: [str(path) for path in paths]
                                for field, paths in plan["attachments"].items()
                            },
                        }
                        for plan in plans
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    require_settings_filled(settings, args.config)
    existing = existing_records(settings)
    written: list[dict[str, Any]] = []
    uploaded: list[dict[str, str]] = []
    for plan in plans:
        record_id = upsert_record(plan["record"], existing.get(plan["key"]), settings)
        if not record_id:
            raise SystemExit(f"missing record id after upsert: {plan['key']}")
        uploaded.extend(upload_attachments(record_id, plan["attachments"], settings))
        written.append(
            {
                "record_id": record_id,
                "key": plan["key"],
                "action": "update" if plan["key"] in existing else "create",
            }
        )
    verify_readback([item["key"] for item in written], settings)
    print(json.dumps({"written": written, "uploaded": uploaded}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
