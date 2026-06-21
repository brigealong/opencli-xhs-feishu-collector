# opencli-xhs-feishu-collector

A small, **config-driven agent skill** that collects a few Xiaohongshu (小红书 / XHS) notes with [opencli](https://github.com/) against an already-logged-in Chromium browser, then upserts the extracted records into a [Feishu / Lark](https://www.feishu.cn/) Bitable via `lark-cli`.

It is meant for **small, user-directed jobs** — a handful of links, a keyword, or a profile — not bulk scraping. Every environment-specific value lives in a local config file, so nothing about a particular Feishu tenant is baked into the code.

## What's in here

```
SKILL.md                              # agent-facing spec (the skill itself)
agents/openai.yaml                    # skill interface metadata
config/feishu.config.example.json     # copy to feishu.config.json and fill in
scripts/creator_content_to_feishu.py  # the Feishu Bitable writer (Python stdlib only)
```

`SKILL.md` is the instruction set an agent (Claude Code, etc.) follows. `scripts/creator_content_to_feishu.py` is a standalone CLI you (or the agent) can also run directly.

## Requirements

- **Python 3.8+** (standard library only — no pip install).
- **opencli** with its Browser Bridge extension connected (used by the agent to drive XHS).
- **lark-cli** installed and logged in to a profile that can write your Bitable.
- An **already-logged-in XHS session** in a Chromium browser. This skill never automates login, captcha, or risk prompts — it stops and asks you.

opencli and lark-cli are **not** bundled; install them yourself.

## Quick start

1. Authorize lark-cli and point the skill at it:

   ```bash
   cp config/feishu.config.example.json config/feishu.config.json
   # edit feishu.config.json: set "profile" to your lark-cli profile
   ```

2. Let the agent resolve the target table. You name the Bitable (or paste its link); the agent locates it with `lark-cli` and asks you to confirm, then caches the resolved ids in your config. (See `SKILL.md` Step 0.) To inspect/align columns:

   ```bash
   python3 scripts/creator_content_to_feishu.py --show-fields
   ```

3. Dry-run first (default — never writes), then apply:

   ```bash
   python3 scripts/creator_content_to_feishu.py notes.json            # dry-run: prints the rows
   python3 scripts/creator_content_to_feishu.py notes.json --apply    # writes to Feishu
   ```

   `notes.json` is one note object, a list, or `{"notes": [...]}`.

## Safety model

- **Config gate:** the writer refuses to `--apply` until `base_token`, `profile`, and `content_table_id` are filled in. Dry-run is the default.
- **Your config stays local:** `config/feishu.config.json` is gitignored. Never commit a filled-in copy — it points at your private Bitable.
- **No login automation:** the skill stops on captcha, risk warnings, login expiry, or any abnormal dialog instead of working around them.

## Field alignment

The writer maps logical fields (`title`, `body`, `keywords`, …) to Bitable column names. Defaults are Chinese (`正文标题`, `正文内容`, …). If your table's columns differ, run `--show-fields` to see the live columns and edit `field_names` in your config. The `record_key` column (default `记录键`) must exist — it is the upsert dedup + read-back key.

## Windows

The script is cross-platform; it resolves and shells out to a Windows `.cmd`/`.exe` `lark-cli` automatically. Use `python` instead of `python3` and backslash paths. See the "Windows (PowerShell) notes" section in `SKILL.md`.

## Disclaimer

Not affiliated with Xiaohongshu or Feishu/Lark. Use it only with accounts and data you are authorized to access, and in line with the relevant platforms' terms of service. Provided as-is under the MIT License.
