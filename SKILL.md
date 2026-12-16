---
name: xiaomi-apk-download
description: 从小米应用商店（app.mi.com / app.market.xiaomi.com）查询应用全量元数据并批量下载 APK。支持包名/appId/关键词定位，输出直链或落盘校验（md5、大小、断点续传、并发、镜像回退），并能按分类批量拉取几百个应用的详情、评分分布、用户评论、权限清单、截图、开发者、隐私链接等商店字段（JSONL 流式输出）。当需要小米商店 apk、安卓应用安装包下载、按包名取 apk、批量拉取应用样本、查应用评分评论/权限/开发者信息、应用商店接口逆向时使用。触发词：小米应用商店、apk 下载、批量下载 apk、app.mi.com、安装包、安卓样本、APK 直链、应用信息、评分、评论、权限。
---

# xiaomi-apk-download

小米应用商店 APK 自动化工具。一个 Python3 单文件 CLI（仅标准库），签名走 MIUI 商店客户端同一套算法，无需 root、无需账号、无需抓包。

## 何时使用

- 需要某个 Android 应用的官方商店安装包（按包名 / appId / 关键词）
- 批量拉取 APK 样本做分析、比对、聚类
- 只要直链，交给别的下载器处理
- 需要复现小米商店接口（签名、参数、错误码）时看 `refs/protocol.md`

## 快速开始

```bash
SK=.agents/skills/xiaomi-apk-download/scripts/mi_apk.py

python3 $SK resolve com.xingin.xhs          # 应用信息 + 直链 + md5
python3 $SK url com.tencent.mm              # 只输出直链
python3 $SK download com.xingin.xhs -o ./apks
python3 $SK search 微博                     # 关键词搜（模糊，见注意事项）
python3 $SK category 11 --size 30 --json    # 分类列表（无签名，带 direct_url）
python3 $SK info com.xingin.xhs             # 全量元数据（评分/评论/权限/截图/开发者）
python3 $SK comments com.tencent.mm -n 5    # 只看评论 + 评分分布
```

## 查询格式（三个子命令通用）

| 写法 | 解析方式 | 精度 |
|---|---|---|
| `com.tencent.mm` | `updateinfo/v2` 按包名精确查 | 精确 |
| `1127` | 直接当 appId（需要包名时由下载接口回填） | 精确 |
| `微信` / `抖音` | 走 `/apm/search` 关键词 | 模糊，返回热度排序 |

**批量输入**：位置参数可给多个；`--file list.txt`（每行一个，`#` 起注释）；`--stdin`（从管道读）。三种可混用，自动去重。

## 子命令

| 命令 | 作用 | 关键参数 |
|---|---|---|
| `resolve <query...>` | 解析成 app 信息 + 直链 + md5，不落盘 | `--json` `--file` `--stdin` |
| `url <query...>` | 只打印直链（裸文本，方便管道） | `--json` `--file` `--stdin` |
| `download <query...>` | 解析 + 下载 + 校验 | `-o DIR` `-j N` `--force` `--url-only` `--json` `--file` `--stdin` |
| `search <keyword>` | 关键词搜索列表 | `--page` `--json` |
| `category <id>` | 分类列表（无签名，含 `direct_url`） | `--page` `--size` `--json` |
| `info <query...>` | 全量元数据：身份、开发者、分类标签、简介/更新日志、评分分布、权限、截图、隐私链接、下载直链，内嵌评论 | `--comments N`（默认 5，0 跳过） `-j N` `--jsonl` `--out FILE` `--category ID` `--page-size N` `--limit N` `--compact` `--multi` `--file` `--stdin` |
| `comments <query...>` | 用户评论 + 星级分布 + 关键词分析，`-n` 会自动翻页采集 | `-n N`（默认 20） `--level all\|good\|bad` `--page` `--max-id` `--json` |

退出码：全部成功 `0`，有任一失败 `1`。`--json` 输出固定形状，便于 agent 解析：

```json
{"ok": true, "outDir": "/abs/path",
 "items": [{"query":"com.xingin.xhs","status":"ok","appId":69661,
            "packageName":"com.xingin.xhs","displayName":"小红书",
            "versionName":"9.58.1","versionCode":9581801,"size":198786688,
            "path":"/abs/path/com.xingin.xhs_9.58.1.apk","md5":"c762d0...",
            "url":"https://pfga-accelerate.market.xiaomi.com/download/AppStore/...",
            "error":null,"skipped":false}]}
```

`status` 取值：`ok`（下载完成）、`url`（`--url-only`）、`failed`（`error` 里有原因）。

## 应用信息 `info`

单条查询直接输出一个 JSON 对象（多条或 `--multi` 时包成 `{ok, items}`）。字段：

| 字段 | 内容 |
|---|---|
| `appId` `packageName` `displayName` `versionName` `versionCode` `apkSize` `icon` | 基础身份 |
| `publisher` | `{name, developerId}` |
| `category` | `{level1, level2, tags[]}` |
| `brief` `description` `changeLog` | 一句话简介 / 完整介绍 / 本版更新日志 |
| `updateTime` `firstRelease` | ISO 本地时间（`updateTime` = 当前版本上架时间，`firstRelease` = 首次上架） |
| `ageClassification` `registrationNum` `privacyUrl` `releaseKeyHash` | 适龄、备案号、隐私政策、签名证书指纹 |
| `security` | 商店安全检测结果（`title`/`link`） |
| `downloadCount` | 累计下载量 |
| `rating` | `{score, scoreByRegion, count, commentScore, histogram{1..5}}` |
| `permissions` | 去重后的权限字符串数组（接口原样是 JSON 字符串，脚本已解析） |
| `media` | `[{type: image|video, url, cover?}]`，截图已拼好 `sf0.market.xiaomi.com/thumbnail/l720q80/` |
| `download` | `{url, mirrors[], size, md5, splits}` |
| `comments` | 最新评论（置顶在前）：`{id,user,content,score,likes,replies,versionName,versionCode,time,timeStr,type,pinned}` |
| `analysis` | 评论分析：`sampled` `available` `scoreDist{1..5}` `avgScore` `avgLength` `newest` `oldest` `byVersion` `praiseKeywords[]` `complaintKeywords[]` |
| `reviewSummary` | 评价总览 `{good, bad, total, canComment}`（需 `--comments > 0`） |
| `type` | `app` / `game` 等（`appTypehood`） |
| `chart` | 榜单标签，如 `社交榜·今日TOP3`（多数应用为空） |
| `certification` | `{goldLabel: 金标认证|None, ccrc: bool}` |
| `flags` | `{isSafe, hasPrivacyRisk, downloadable, downloadDisable, unfitnessType, isSystemApp, richMedia, standaloneApp, supportMinorsMode, ageLimitPopUp, isForbidDownloadOnChild, seniorsApk}` |
| `securityTags` | 商店安全标签标题数组，如 `["安全","人工亲测"]` |
| `suitableType` `subscribe` | 适用类型；预约信息 `{num, state}` |
| `sizeDetail` | `{apkSizeV2, dynamicApkSize, smallApkSize, appendSize}` |
| `images` | `{hdIcon, banner}`（高清图标 / 横幅，已拼缩略图 URL） |
| `categoryIds` | `{intl, level1, level2, level1V2, level2V2}` 分类 id 家族 |
| `targetSdkVersion` | 目标 SDK（来自 updateinfo，详情接口里没有） |
| `apk` | 主包体 `{type: standalone|split, module, compressPath, compressSize, diffSize}` |
| `engine` | 下载引擎标记 `{useSelfEngine, useSpeedInstallV2, bspatchVersion, patchThreads, isAfterCheckPackageMd5, totalDownloadSize, compressType}` |
| `permissionIds` | 商店内部权限 id 数组（数字，和 `permissions` 的字符串一一对应） |

### 读评论做分析

`info --comments N` 会**自动翻页**直到凑够 N 条（单页服务端约返 25 条），同时给出 `analysis`：星级分布、各版本评论数与均分、好评/差评关键词。`--level good|bad` 只看 4–5 星或 1–3 星，差评是找问题最快的入口。

```bash
# 差评 100 条 + 关键词，找当前版本痛点
python3 $SK comments com.tencent.mm -n 100 --level bad

# 抓 50 条评论连同完整元数据，一次给 agent 做判断
python3 $SK info com.xingin.xhs --comments 50 --compact

# 分页游标继续深挖（配合 --json 里的 nextMaxCommentId）
python3 $SK comments com.sina.weibo -n 20 --max-id 1797082276373 --page 2 --json
```

`analysis` 字段示例（小红书，30 条）：

```json
{"sampled":30,"available":110714,"scoreDist":{"1":13,"2":0,"3":3,"4":5,"5":9},
 "avgScore":2.9,"avgLength":26.6,"newest":"2026-12-15T09:00:54",
 "byVersion":{"9.58.1":{"count":18,"bad":9,"avgScore":2.61}},
 "complaintKeywords":[{"term":"申诉","count":5},{"term":"封号","count":4}],
 "praiseKeywords":[{"term":"喜欢","count":4}]}
```

关键词是本地 2–4 字 n-gram 统计（无第三方依赖），已过滤常用虚词；`byVersion` 里 `bad` 是该版本 1–3 星条数，能直接定位「哪个版本突然挨骂」。

## 批量元数据（几百个应用）

每个应用要打 3 个接口（updateinfo → download 元数据 → detail，加评论是 4 个），批量请开并发并把评论关掉：

```bash
SK=.agents/skills/xiaomi-apk-download/scripts/mi_apk.py

# 整个分类的包名 + 并发抓元数据，JSONL 落盘
python3 $SK info --category 11 --page-size 2000 --limit 300 --comments 0 \
  -j 10 --jsonl --out meta300.jsonl

# 自己的包名清单（一行一个 / 支持带注释）
python3 $SK info --file targets.txt --comments 0 -j 8 --jsonl --out meta.jsonl

# 管道进来
cat targets.txt | python3 $SK info --stdin -j 8 --jsonl > meta.jsonl
```

实测：299 个应用 / 0 失败 / 48 秒（`-j 10 --comments 0`），产出 1.5 MB JSONL；覆盖率 publisher 100%、description 100%、permissions 100%、截图 100%、releaseKeyHash 100%、md5 100%，评分 73%（新上架或无评分应用为空，属正常）。

- `--jsonl` 每条一行，适合 `jq`/pandas 逐行消费；`--out` 直接写文件，stdout 保持干净
- 顺序与输入一致，单条失败不会中断整批，失败记录是 `{query,status:"failed",error}`，退出码 1
- `--category <id> --page-size 2000` 能一次拿整个分类的包名（单分类约 1500–2000 个）
- `--limit N` 截断数量；`--comments N` 把评论一起抓（每应用 +1 请求）
- 300 条记录约 1.5 MB，全部驻留内存后再写盘；上万个请分批跑

## 批量下载

```bash
# 从文件读，4 并发，产物落到 ./apks
python3 $SK download --file targets.txt -o ./apks -j 4

# 分类前 100 个包名，管道直接喂给下载
python3 $SK category 11 --size 100 --json \
  | python3 -c 'import json,sys;[print(a["packageName"]) for a in json.load(sys.stdin)["items"]]' \
  > targets.txt
python3 $SK download --file targets.txt -o ./apks -j 8 --json > result.json

# 先看清单再决定要不要下
python3 $SK resolve --file targets.txt --json | python3 -c 'import json,sys;[print(i["packageName"], i["versionName"], round((i.get("size") or 0)/1048576,1),"MB") for i in json.load(sys.stdin)["items"]]'
```

## 行为细节

- 文件名固定为 `<packageName>_<versionName>.apk`；同名文件大小与 md5 都对得上时直接跳过（`skipped:true`），重跑同一批近乎零耗时；残缺文件走断点续传；`--force` 强制重下
- 下载中先写目标文件，失败自动换镜像（`hosts[1]`）重试 3 次；结束校验 `PK` 文件头、字节数、响应里的 md5，任一不符即判失败
- 单个请求 30s 超时，下载 120s；失败重试 3 次，指数退避
- 全部标准库，无第三方依赖；`python3` 版本 ≥ 3.8

## 注意事项

- **关键词搜索是模糊的**：`/apm/search` 返回热度/广告排序，微信、抖音、小红书这类头部应用可能根本不在结果里。要精确定位一律用包名或 appId。
- **版本永远是商店当前在架版本**，接口不支持回退历史版本。
- **split 包**：响应 `apks` 数组长度 >1 时（少数动态特性应用），`splits` 字段会标出数量，当前仅下载 `apks[0]`（base 包）。
- **限速**：单机 5–10 req/s 是安全区间，批量跑请把 `-j` 控制在 4–8，别开 50。
- `info` 每个应用最少打 3 个接口（updateinfo → download 元数据 → detail），要评论时再加 1–N 次翻页
- 评论请求的 `commentLevel` 必须是数字（0/1/2），传字符串会间歇性 400；脚本内部已归一化，`--level good\|bad\|all` 放心用
- 签名 GET 失败会在重试时重新生成 nonce（旧 nonce 被服务端判无效时不会白重试）
- `oaId` 每进程随机生成（服务端不校验该字段，实测随机/全 0/空/缺省都能过）；要固定就设环境变量 `MI_APK_OAID=...`，比 `resolve` 慢一些，批量查元数据建议 `--comments 0`。
- **网页下载入口已废**：`app.mi.com/download/{appId}` 现在 302 回详情页并提示维护中，不要走那条。
- 分类 id 示例：3 旅行、9 购物、11 新闻资讯、14 医疗健康；`0` 为全部。

## 参考

- `refs/protocol.md`：接口清单、签名算法逐步拆解、必填参数、错误响应
