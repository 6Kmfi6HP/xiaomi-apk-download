# xiaomi-apk-download

A single-file Python CLI and agent skill for the Xiaomi app store (`app.mi.com` / `app.market.xiaomi.com`):
look up apps by package name, appId or keyword, pull the full store metadata, read reviews, and batch-download
APKs with md5/size verification.

No account, no root, no third-party dependencies — Python 3.8+ standard library only.

## What it does

| Command | Purpose |
|---|---|
| `resolve <query...>` | package / appId / keyword → appId, version, size, md5, direct APK URL |
| `url <query...>` | print direct APK URLs only |
| `search <keyword>` | keyword search (hotness ranked) |
| `category <id>` | category listing (unsigned, includes `direct_url`) |
| `info <query...>` | full metadata: publisher, category, description, changelog, ratings, permissions, screenshots, privacy URL, `targetSdkVersion`, flags, plus reviews and a review analysis block |
| `comments <query...>` | reviews with paging, `--level good\|bad` filter, 1–5 star histogram, keyword extraction |
| `download <query...>` | resolve + download + verify (resume, mirror failover, md5/size check) |

All subcommands accept multiple queries, `--file list.txt` (one per line, `#` comments) and `--stdin`.
Batch runs support `-j N` workers, `--jsonl` (one JSON object per line) and `--out FILE`.

## Install as an agent skill

Copy the folder to your agent's skill directory:

```bash
mkdir -p ~/.agents/skills
cp -R xiaomi-apk-download ~/.agents/skills/
```

Then run it directly:

```bash
SK=~/.agents/skills/xiaomi-apk-download/scripts/mi_apk.py
python3 $SK --version
```

## Quick start

```bash
# resolve a package name
python3 scripts/mi_apk.py resolve com.xingin.xhs

# only the direct link
python3 scripts/mi_apk.py url com.tencent.mm

# download to ./apks and verify md5/size
python3 scripts/mi_apk.py download com.xingin.xhs -o ./apks

# full metadata + 30 reviews + analysis
python3 scripts/mi_apk.py info com.xingin.xhs --comments 30 --compact

# 100 bad reviews, keyword summary
python3 scripts/mi_apk.py comments com.tencent.mm -n 100 --level bad

# batch: 300 apps from category 11 (news), 10 workers, JSONL to disk
python3 scripts/mi_apk.py info --category 11 --page-size 2000 --limit 300 \
  --comments 0 -j 10 --jsonl --out meta300.jsonl

# batch download from a package list
python3 scripts/mi_apk.py download --file targets.txt -o ./apks -j 4 --json
```

## Output shape

`info --jsonl` emits one object per app:

```json
{
  "status": "ok",
  "appId": 69661,
  "packageName": "com.xingin.xhs",
  "displayName": "小红书",
  "versionName": "9.58.1",
  "versionCode": 9581801,
  "apkSize": 198786688,
  "publisher": {"name": "行吟信息科技（上海）有限公司", "developerId": 75396},
  "category": {"level1": "聊天社交", "level2": "社区", "tags": ["综合社区", "社区"]},
  "rating": {"score": 4.0, "count": 110714, "histogram": {"1": 14118, "2": 1514, "3": 1862, "4": 3602, "5": 89618}},
  "downloadCount": 10886314059,
  "permissions": ["android.permission.ACCESS_FINE_LOCATION", "..."],
  "media": [{"type": "image", "url": "https://sf0.market.xiaomi.com/thumbnail/l720q80/AppStore/..."}],
  "download": {"url": "https://.../download/AppStore/...", "mirrors": ["..."], "size": 198786688, "md5": "...", "splits": 1},
  "targetSdkVersion": 36,
  "flags": {"isSafe": false, "hasPrivacyRisk": false, "downloadable": 0, "standaloneApp": false},
  "securityTags": ["安全", "人工亲测"],
  "comments": [{"id": 1797318355902, "user": "25***80", "content": "...", "score": 5, "likes": 1, "replies": 0, "versionName": "16.12.1", "timeStr": "18小时以前", "pinned": false}],
  "reviewSummary": {"good": 93220, "bad": 15632, "total": 110714, "canComment": true},
  "analysis": {
    "sampled": 30,
    "scoreDist": {"1": 13, "2": 0, "3": 3, "4": 5, "5": 9},
    "avgScore": 2.9,
    "byVersion": {"9.58.1": {"count": 18, "bad": 9, "avgScore": 2.61}},
    "complaintKeywords": [{"term": "申诉", "count": 5}, {"term": "封号", "count": 4}],
    "praiseKeywords": [{"term": "喜欢", "count": 4}]
  }
}
```

`comments` keys are the subset shown; `SKILL.md` has the complete field table.

## How the API works

Requests to `app.market.xiaomi.com/apm/*` carry `_n` (nonce), `_s` (signature) and `_v=1`:

1. Build a canonical string from the URL: host reversed then discarded, path kept, whitelisted query params sorted case-insensitively, values reversed.
2. `algo = timestamp_ms % 4` → `0:HmacMD5 1:HmacSHA256 2:HmacSHA1 3:HmacSHA384`, key `"good luck!" + nonce`.
3. Encode the digest with Xiaomi's custom base64 alphabet, no padding.
4. `updateinfo/v2` is a POST whose form body is signed the same way.

The request fingerprint includes an `oaId` (anonymous advertising id). The store does not validate it —
fixed, random, all-zeros, empty or omitted all pass every signed endpoint — so the script sends a random
16-hex value per process; set `MI_APK_OAID=<value>` to pin one.

Full parameter lists, response fields, `commentLevel` values and gotchas are in [`refs/protocol.md`](refs/protocol.md).

## Changelog

- **1.4.1** — `oaId` randomized per process (store ignores the field); `MI_APK_OAID` override
- **1.4.0** — review paging, `--level good|bad` filter, keyword analysis, `commentLevel` numeric fix
- **1.3.0** — extra `info` fields (flags, security tags, permission ids, targetSdkVersion, apk/engine, reviewSummary)
- **1.2.0** — concurrent batch `info`, `--jsonl`, `--out`, `--category` discovery
- **1.1.0** — `info` and `comments` subcommands
- **1.0.0** — `resolve`, `url`, `search`, `category`, `download` with signing, resume and md5 verification

## Measured behaviour

- 299 apps from one category: 299/299 ok in 48 s with `-j 10 --comments 0` (1.5 MB JSONL)
- 8 APK batch download: md5 + size + manifest `versionName`/`application-id` all match the API response
- Re-running a completed batch skips finished files (`skipped: true`), 8/8 in 2.4 s
- `comments -n 60 --level bad` returns 60 reviews, all 1–3 stars, with a cursor (`nextMaxCommentId`) for deeper paging
- `category` with `pageSize=2000` returns a whole category (about 1500–2000 apps) in one request

## Limits

- Keyword search is hotness ranked and may omit popular apps; use package names for exact lookups.
- Only the version currently live in the store is served; no historical versions.
- `apks` with more than one entry (split APKs) — only the base `apks[0]` is downloaded, `splits` reports the count.
- Keep concurrency around 4–10; the store starts answering `400` on the review endpoint if you push harder.
- `commentLevel` must be a numeric string (`0`/`1`/`2`); the script normalises it for you.
