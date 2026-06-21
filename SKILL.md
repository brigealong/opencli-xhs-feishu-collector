---
name: xhs-executor-opencli-feishu-portable
description: Config-driven opencli route for small Xiaohongshu (XHS) collection jobs that sync to a Feishu Bitable. Execute lightweight XHS collection with opencli against an already logged-in Chrome, Edge, or other Chromium browser session, then sync extracted records to a Feishu Bitable that is described entirely in a per-environment config file. Use when the user provides XHS links, search keywords, user/profile IDs, or a small ad hoc collection request and wants results written to their own Feishu base/table. Requires config/feishu.config.json to be filled in before any write.
---

# XHS Collector: OpenCLI → Feishu

A lightweight, config-driven opencli route for small XHS collection jobs that need Feishu Bitable output. Every environment-specific value (Feishu base token, lark-cli profile, target table id, column names, proxy behaviour) lives in `config/feishu.config.json` instead of being hardcoded — the skill will not write to Feishu until that config exists and is filled in.

It is intended for small, user-directed runs; for large batches or formal evidence pipelines, drive it from your own orchestrator.

## Step 0 — Resolve the target table (config is the cache; discover + confirm only when needed)

`config/feishu.config.json` is this skill's memory of the **already-confirmed** target table. Run this gate before any capture or Feishu command. The user should never have to hunt for raw base/table IDs — they name the table, the agent locates it, the user confirms once, and it is cached.

1. **Is the target already cached?** Read the config and check whether `profile`, `base_token`, and `content_table_id` are all filled (no `<...>` placeholders):

```bash
cat config/feishu.config.json 2>/dev/null
```

   - Filled **and** the user is not switching to a different table → the target was confirmed on a previous run; **reuse it silently** and go to Preflight. Do not re-ask.
   - No config file (first use), placeholders still present, or the user says the table changed → go to step 2.

2. **Discover + confirm (with the user — do not guess silently):**

   a. Ensure the config exists and `profile` is set. Setting `profile` is the user **authorizing the agent to call lark-cli as that identity**:

   ```bash
   cp config/feishu.config.example.json \
      config/feishu.config.json
   ```

   If you do not know which `lark-cli` profile to use, ask the user (or run `lark-cli profile` / `lark-cli doctor`) and write it into `profile`.

   b. Ask the user to **name the target Bitable in natural language** (or paste its link). Then locate it via lark-cli — the agent does the lookup, not the user:

   - Link pasted → read the ids straight from the URL: `.../base/<base_token>?table=<table_id>&view=...`.
   - Name only → search by title, then list that base's tables:

   ```bash
   LARK_CLI_NO_PROXY=1 lark-cli --profile <profile> drive +search --query "<表格名>" --doc-types bitable --only-title --as user
   # the matched bitable file's token is the base_token; then list its tables to find the right one:
   LARK_CLI_NO_PROXY=1 lark-cli --profile <profile> base +table-list --base-token <base_token> --as user
   ```

   (If the Bitable lives under a Wiki node, the search may return a wiki entry — resolve its obj_token to use as `base_token`.)

   c. **Show the user the resolved base + table (names and ids) and get explicit confirmation.** Semantic matching of the name is the agent's job; the final pick is the user's. Do not write to config or Feishu before the user confirms.

   d. On confirmation, write the confirmed `base_token` and `content_table_id` into `feishu.config.json` so the next run reuses them without asking, then do Step 0b (field alignment).

The script also enforces this gate on `--apply` (it exits with "config has unfilled required values") as a backstop. `feishu.config.json` is gitignored; never commit a filled-in copy. You can point at a different config path with `--config <path>` or `XHS_FEISHU_CONFIG`.

## Step 0b — Align table columns (only if your table differs from the defaults)

The script does not auto-discover the table schema; it writes to the column names in `field_names` (defaults: `记录键`, `正文标题`, `正文内容`, …). If your target table uses the same column names, skip this step. If you are not sure, align it yourself — the script fetches the real columns, you decide the mapping:

1. After the config has the real `base_token` / `profile` / `content_table_id`, list the live columns and the current mapping:

```bash
python3 scripts/creator_content_to_feishu.py --show-fields
```

2. Compare the printed real columns against the `logical -> column` mapping. For any logical field whose default column name is **not** in your table, edit `field_names` in `feishu.config.json` so it points at your real column name (semantic match is your call: e.g. `正文标题` ↔ `标题` ↔ `title`).
3. `record_key` (default `记录键`) **must** map to a column that exists — it is the upsert dedup key and the write-back check key. If your table has no such key column, either add one or point `field_names.record_key` at an existing unique-key column.
4. Re-run `--show-fields` (or a dry-run) until every logical field maps to a real column. `--show-fields` and dry-run never write.

## Boundaries

- Use the user's current logged-in Chromium browser: Chrome, Edge, or another browser with the opencli Browser Bridge extension connected. Do not hardcode Edge.
- If no logged-in XHS session is available, open XHS and ask the user to log in manually. Do not automate login, captcha, SMS, QR confirmation, or risk prompts.
- Stop on captcha, risk warning, account restriction, login expiry, or abnormal dialogs. Record the blocker instead of retrying around it.
- Keep runs small and user-directed. For large batches or formal evidence pipelines, drive this skill from your own orchestrator / capture stack rather than scaling it up here.
- Feishu writes require explicit user authorization, a filled-in config, and write identity. Dry-run first.

## Preflight (tooling)

1. Verify opencli and lark-cli are installed in this environment:

```bash
which opencli lark-cli
opencli doctor
```

   If either is missing, install/configure it for this machine before continuing — neither is bundled with the skill. `lark-cli` also needs the `profile` named in your config to be authenticated.

### Windows (PowerShell) notes

The script itself is cross-platform; only the shell idioms differ. Equivalents:

```powershell
Get-Command opencli, lark-cli      # instead of: which opencli lark-cli
opencli doctor
python scripts\creator_content_to_feishu.py --show-fields   # use `python`, not `python3`
Copy-Item config\feishu.config.example.json config\feishu.config.json   # instead of cp
```

- Use `python` (not `python3`) and backslash paths.
- The script auto-resolves `lark-cli` and routes through the shell when it is a `.cmd`/`.bat` shim, so a Windows-installed lark-cli works without changes. `lark-cli` must still be on `PATH` and logged in to the `profile` in your config.
- The bundled config gate, `--show-fields`, dry-run, and `--apply` all behave the same on Windows.

2. If `opencli doctor` says the extension is not connected, ask the user to open a browser with Browser Bridge enabled, then rerun `opencli doctor`.
3. Choose a stable session name, usually `xhs-opencli`.
4. Open XHS and verify the session:

```bash
opencli browser xhs-opencli open https://www.xiaohongshu.com/explore
opencli browser xhs-opencli get title
opencli browser xhs-opencli get url
opencli browser xhs-opencli state
```

If the user already has a logged-in tab, bind it instead:

```bash
opencli browser xhs-opencli bind
```

If `opencli browser <session> ...` misparses arguments, use the installed node entry directly for the same command:

```bash
OPENCLI_MAIN="$(python3 - <<'PY'
import os, shutil
print(os.path.realpath(shutil.which("opencli")))
PY
)"
node "$OPENCLI_MAIN" browser xhs-opencli get title
```

## Input Routes

Normalize user input into one of these routes:

| Input | Route |
|---|---|
| XHS note URL | Open the URL, extract one record. |
| Keyword | Open XHS search, collect only the requested top N results. |
| User/profile ID | Open `https://www.xiaohongshu.com/user/profile/<id>`, collect only the requested top N visible notes. |
| Mixed list | Process one item at a time and keep per-item status. |

Use direct URLs where possible. For keywords, prefer the site UI/search URL over scripted API calls. Keep the original input in the output record.

## Extraction

Use `opencli browser ... state`, `extract`, `get title`, and visible links/text first. Avoid `eval` unless the visible DOM snapshot is insufficient and the user explicitly accepts that route.

For each note, collect the fields that are visible and relevant to the target table:

```json
{
  "noteId": "",
  "note_url": "",
  "title": "",
  "body": "",
  "keywords": [],
  "author": "",
  "likes": null,
  "collects": null,
  "comments": null,
  "source_input": "",
  "captured_at": ""
}
```

Do not invent missing counts or text. Leave unknown fields blank/null and record why.

## Feishu Writeback

Prefer the bundled script; do not create another Feishu writer unless this route cannot cover repeated real work.

Use the bundled `scripts/creator_content_to_feishu.py`. It reads target base/table/profile/field-names from your config file, accepts one note object, a list, or `{"notes": [...]}`, and is dry-run by default:

```bash
# dry-run (no config values required, just the file present)
python3 scripts/creator_content_to_feishu.py /path/to/content.json

# apply (requires base_token/profile/content_table_id filled in config)
python3 scripts/creator_content_to_feishu.py /path/to/content.json --apply --as user

# or point at an alternate config
python3 scripts/creator_content_to_feishu.py /path/to/content.json --config /path/to/feishu.config.json --apply
```

For a user-specified custom Bitable table not covered by the content schema, use `lark-cli` directly with the base/table/profile from the config:

```bash
LARK_CLI_NO_PROXY=1 lark-cli --profile <profile> base +field-list --base-token <base> --table-id <table> --as user
LARK_CLI_NO_PROXY=1 lark-cli --profile <profile> base +record-upsert --base-token <base> --table-id <table> --json '<record-json>' --as user
LARK_CLI_NO_PROXY=1 lark-cli --profile <profile> base +record-list --base-token <base> --table-id <table> --field-id 记录键 --limit 20 --as user
```

Before applying writes, show the dry-run payload: target base/table, profile, identity, record count, and record keys. After applying, read back the written keys.

## Outputs

Return a compact run summary:

- browser/session used
- config file used (path)
- input count and successful record count
- skipped/blocked inputs with reasons
- Feishu target and write mode (`dry-run` or `apply`)
- readback result when writes were applied
