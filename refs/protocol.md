# 小米应用商店接口协议速查

## 接口

| 用途 | 方法 | URL | 签名 |
|---|---|---|---|
| 包名 → 应用信息 | POST | `https://updateinfo.market.xiaomi.com/apm/updateinfo/v2?lo=CN` | 表单签名 |
| 关键词搜索 | GET | `https://app.market.xiaomi.com/apm/search` | `_n/_s/_v` |
| 下载元数据 | GET | `https://app.market.xiaomi.com/apm/download/{appId}` | `_n/_s/_v` |
| 应用详情页 | GET | `https://app.mi.com/details?id={pkg}` | 无 |
| 分类列表 | GET | `https://app.mi.com/categotyAllListApi?page=0&categoryId=11&pageSize=30` | 无 |
| APK CDN | GET | `{hosts[0]}{apks[0].url}` | 无 |

请求头：`User-Agent: Dalvik/2.1.0 (Linux; U; Android 16; 2509FPN0BC Build/BP2A.250605.031.A3)`

## 下载元数据（核心）

`GET https://app.market.xiaomi.com/apm/download/{appId}?<params>&_n=<nonce>&_s=<sig>&_v=1`

必带参数（场景 `detail`）：
`ad=0 appId=<id> bundleType=main callerPackage=com.xiaomi.market callerSignature=88daa889de21a80bca64464243c9ede6 downloadGrantType=0 downloadImmediately=false launchWhenInstalled=false entrance=detail pageTag=detail pName=<pkg> packageName=<pkg> pos=detailInstallBtn ref=detail refPosition=0 refs=input-searchResult-detail/<id> releaseType=0 sid=<instance_id>default senderPackageName=com.xiaomi.market sourcePackage=com.xiaomi.market supportCompressType=1 supportModifyUrl=true supportSdm=true supportSpeedInstall=true supportCloudProfile=true supportCloudVerify=true isLightToFull=false useCache=false previousFromRef=detailInstallBtn`

外加公共指纹参数（`co la lo cpuArchitecture device deviceType model os osV2 osBigVersionCode osBigVersionName androidVersion sdk resolution densityDpi densityScaleFactor miuiBigVersionCode miuiBigVersionName marketVersion pageConfigVersion webResVersion hybridFrameworkVersion hasGMSCore supportedIslandVersion instance_id network newUser ro activedTimeInterval installDay launchDay oaId`）和能力开关（`ARCoreApkVersion childMode clientConfigVersion clientFlag debugMode downloadRestriction downloadRestrictionMode isMiuiLite isSupportIsland isSupportMessageBox isSupportQuickGameInstall isSupportUninstall isTangoEnabled minorsMode needBlockWelfare privacyCompliance rankTypeV2 rustRuntimeVersion supportAgent supportBundle supportDownloaderUpdate supportOperateIcon supportPatchVer supportSmallApk useExpId`）。

响应关键字段：
```json
{"apks":[{"module":"main","type":"standalone","url":"AppStore/<hash>","hash":"<md5>","size":198786688}],
 "hosts":["https://pfga-accelerate.market.xiaomi.com/download/",
          "https://fgc0.market.xiaomi.com/download/"],
 "host":"https://pfga-accelerate.market.xiaomi.com/download/",
 "packageName":"com.xingin.xhs","versionName":"9.58.1","versionCode":9581801,
 "apkSize":198786688,"bspatchVersion":2,"compressType":1}
```
- 直链 = `hosts[0] + apks[0].url`，`hosts[1]` 是备用镜像
- `apks[].hash` 是整包 md5，可直接校验
- 支持 `Range` 请求（实测 206）
- 空 `apks` 时看 `unfitnessDesc` / `errorDesc`（如「维护中」「版本不匹配」）

## updateinfo/v2（包名 → appId）

`POST`，`Content-Type: application/x-www-form-urlencoded`，正文是签名后的全部字段。

关键字段：`packageName`（可逗号批量）、`packageVersionCode`（与包名等长的逗号列表）、`versionCode`（同样等长）、`oldApkHash`、`installedByMarket`、`apkSource`、`splits`、`androidVersion`、`ref=update`、`showUnfitnessApp=true`、`downloadRestriction=1`、`invalidSystemPackageHash=null` 等。

坑：
- **`packageVersionCode` 和 `versionCode` 必须同时给**，缺一个只返回 `code/message`，没有 `listApp`
- 个数与 `packageName` 不一致时返回 `{"code":-1,"message":"packageVersionCode与packageName个数不相同"}`
- 成功返回 `listApp`（普通应用）+ `miuiApp`（系统应用），元素含 `appId / packageName / displayName / versionName / versionCode / apkSize / publisherName`
- `support64Pkgs` 里出现的包名表示商店认识这个包

## 签名算法（`_n / _s / _v`）

1. `nonce = "<epoch_ms>_<rand 0-999>"`；`_n = urlencode(nonce)`；`_v=1`
2. 构造待签串 `arrange(url, nonce)`：
   - 对 URL 做 `unquote_plus`
   - 取 `?` 前部分：host 段逐字符**前插**到 buffer（等价于反转），遇到第 3 个 `/` 时追加 `"\n/"`，之后路径逐字符后加
   - 追加 `"\n"`
   - query 切成参数，过滤掉 `_n=` `_s=` `_v=`，再追加 `_n=<nonce>`
   - 生成 `_p`：按当前顺序遍历参数，key 在白名单内则追加 `key`，且只要该参数不是列表最后一个元素就追加 `;`（所以常常见到末尾悬空 `;`），再追加 `_p=<plist>`
   - 所有参数按 key 忽略大小写排序
   - 逐个输出：`key` + 对每个 `=` 后值段输出 `"&" + 反转后的值` +（非最后一个参数）`=`
   - **丢到第一个 `\n` 为止的内容**，保留 `\n` 之后的部分（即最终只有 `/path` + 参数串）
3. 选择算法：`epoch_ms % 4` → `0:HmacMD5 1:HmacSHA256 2:HmacSHA1 3:HmacSHA384`
4. `key = "good luck!" + nonce`，对 `arrange` 结果的 UTF-8 字节做 HMAC
5. 用小米自定义 64 字符表编码，无 padding：`leDTKhmg4MafVFp73x6djvLiHn2G9XPruARBwS0q1OzNJt8WobZsQcYyEICk5U-_`
6. `url + "?_n=<enc nonce>&_s=<enc sig>&_v=1"`

POST 表单签名（updateinfo）：先用 `url + ("&"|"?") + 已编码的字段串` 算 `_s`，再把 `_n/_s/_v` 放进字段一起作为表单体发送。不涉及 `signature=` 参数（那是登录态的另一种签名，匿名调用不需要）。

白名单（`SIGNED_KEYS`）见 `scripts/mi_apk.py`；不在名单里的参数不参与签名、也不进 `_p`。

服务端对 `_p` 末尾是否带 `;` 容错，两种都能过；脚本按客户端原样保留。

## 匿名设备指纹（可用值）

```
co=CN la=zh lo=CN cpuArchitecture=arm64-v8a device=popsicle model=2509FPN0BC
os=OS3.0.315.0.WPBCNXM osV2=同 androidVersion=16 sdk=36
resolution=1200*2608 densityDpi=480 densityScaleFactor=3.0
miuiBigVersionCode=816 miuiBigVersionName=V816 osBigVersionCode=3 osBigVersionName=OS3.0
marketVersion=40007460 pageConfigVersion=18432101 webResVersion=3193
hybridFrameworkVersion=13170201 hasGMSCore=true supportedIslandVersion=3
oaId=<16 位十六进制，每进程随机；服务端不校验，见下> instance_id=<16 位十六进制，可随机> network=unknown ro=unknown
```
UA 里的机型 / Build 必须与 `model` / `os` 对得上，否则部分接口降级返回空列表。

## 错误响应

| 现象 | 含义 |
|---|---|
| HTTP 400 `{"errDesc":"不合法的请求","errCode":1}` | `/apm/*` 路径存在但缺签名或签名错 |
| HTTP 404 一页 HTML | 路径不存在 |
| updateinfo `{"code":-1,"message":"packageVersionCode与packageName个数不相同"}` | 两个版本号字段没对齐 |
| `listApp` 为空、`support64Pkgs` 有该包 | 版本号字段缺失 |
| 下载元数据 `apks` 为空 | 该版本未开放 / 应用维护中 |

## 已知失效 / 不推荐

- `GET https://app.mi.com/download/{appId}` → 现 302 回 `details?id=<pkg>`，网页按钮显示「维护中」，别再依赖
- 关键词搜索会过滤掉部分头部应用（微信、抖音、小红书都可能搜不到），精确查找用包名走 `updateinfo/v2`
- 详情页 HTML 里 `var qs = 'appId=' + encodeURIComponent("<appId>")` 可作 appId 兜底来源

## 应用详情（`info`）

`GET https://app.market.xiaomi.com/apm/app/tabs/basicInfo/{appId}?<detail params>&_n/_s/_v`

detail 参数：`bottomTab=true feReload=false isNewUI=true ref=detail minacompatible=1 native=1 entrance=detail pageTag=detail bundleType=main pageRef=com.miui.home originalPageRef=com.miui.home sourcePackage=com.xiaomi.market senderPackageName=com.xiaomi.market callerPackage=com.xiaomi.market callerSignature=88daa889de21a80bca64464243c9ede6 previousFromRef=searchResult suggestV=1 supportSlide=1 pos=detailInstallBtn sid=<instance_id>default packageName=<pkg> oldVersionCode=0 releaseType=0 refs=input-searchResult-detail/<appId> supportH5=2 supportBetaApp=true supportGameLottery=true supportCorpInternal=true supportSmallApk=true safeModeCheck=false safeModeType=0 gameCenterVersionCode=135100100 minaPlatformVersion=13170003 voiceAssistVersion=507513001 personalAssistantVersion=253081`

响应形状：`{appInfo:{...123 字段...}, detailTabList:[{type:"detailTabAppInfo", data:{detailTabBriefShow:{}, detailVideoAndScreenshotList:[]}}], tabs:[...], success, host, thumbnail}`

`appInfo` 里脚本用到的字段：

| 字段 | 说明 |
|---|---|
| `displayName` `packageName` `appId` `versionName` `versionCode` `apkSize` | 基础 |
| `publisherName` `developerId` `developerInfo{hasSameDevApp}` | 开发者 |
| `level1CategoryName` `level2CategoryName` `appTags[{tagName}]` | 分类 / 标签 |
| `briefShow` `briefUseIntro` | 一句话简介 |
| `downloadCount` | 累计下载（注意：是 64 位计数，如 10,886,314,059） |
| `ratingScore` `ratingScoreJson` `ratingTotalCount` `commentScore` `headImage` `headerCardInfos` | 评分与评论数 |
| `ageClassification` `registrationNum`（或 `h5TraceParams.registrationNum`） `extraData.privacyUrl` | 合规信息 |
| `releaseKeyHash` | 签名证书 md5（32 hex） |
| `securityInfo{type,title,link}` `securityTagList` | 商店安全检测 |
| `usesPermissions` | **JSON 编码的字符串**（不是数组），如 `"[\"android.permission...\",...]"`，需 `json.loads`；脚本已解析去重 |
| `screenshot`（逗号串） 或 `detailTabList[0].data.detailVideoAndScreenshotList[{screenshot,type,orientation}]` | 截图路径列表，type=0 为图 |
| `icon` | `AppStore/<hash>`，缩略图拼 `https://sf0.market.xiaomi.com/thumbnail/<spec>/<path>` |
| `updateTime` `createTime` `preDownloadTime` | 毫秒时间戳 |
| `unfitnessType` `downloadDisable` `status` | 可下载性标记 |
| `extraData` `reportParams` `h5TraceParams` `traceParams` | 杂项 |

`detailTabBriefShow` 里有 `briefShow / publisherName / changeLog / updateTime / versionName / introduction / registrationNum / privacyUrl`——完整的应用介绍和更新日志在这里（`appInfo` 里只有简介一句话）。

## 评论 / 评分分布（`comments`）

`GET https://app.market.xiaomi.com/apm/usercomment/app/listV2?<params>&_n/_s/_v`

params：`bottomTab=true feReload=false isNewUI=true sourcePackage=top.app.market previousFromRef=detail/<appId> count=<N> itemId=<appId> versionCode=<vc> oldVersionCode=<vc> native=1 maxCommentId=0 page=0 commentLevel=0 pageRef=top.app.market supportSlide=1 suggestV=1 minacompatible=1`

响应 `list` 是**混合块数组**，按 `type` 区分：

| type | data |
|---|---|
| `rateApp` | `{commentAble}` |
| `ratingsAndReviews` | `{title, point1Count..point5Count, totalCount, score, showMore}` — 1–5 星分布 |
| `extension` | `{goodCount, badCount, totalCount}` |
| `stickComment` | `{main:{...评论对象...}}` — 置顶 |
| `comment` | `{title, main:{...评论对象...}}` |

评论对象：`id userKey userKeyV2 userName(打码如 18***10) userIcon content updateTime updateTimeStr versionCode versionName score(1-5) likeCount subCommentCount commentType`。

`count` 只是建议条数：请求 20 条时服务端一次返回 25 条（含置顶），实际数量总是偏多；分页用 `maxCommentId=<上次的 recentMinCommentId>` + `page` 递增，实测两页评论 id 无重叠。`hasMore` 指示是否还有下一页。

`commentLevel` 过滤档位（服务端侧过滤，实测有效）：

| 值 | 含义 | 实测 |
|---|---|---|
| `0` | 全部 | 混合星级 |
| `1` | 好评 | 返回 4–5 星 |
| `2` | 差评 | 返回 1–3 星（多为 1 星） |

**坑**：`commentLevel` 必须是数字字符串（`0`/`1`/`2`）。传 `all` 这类非数字值服务端大多时候能返回数据，但并发批量下会间歇性回 `HTTP 400 不合法的请求`（实测 6 并发约 30–50% 失败，且重试同一参数仍失败）；脚本在接口边界统一归一化为数字了。

评论对象里还有 `subCommentCount`（回复数，已映射为 `replies`）、`commentType`、`businessType`、`curUserLike`、`userKey(V2)`、`toUserKey`、`userType(s)` —— 后几个是内部标识，脚本不输出。

## 同开发者 / 其它

`GET https://app.market.xiaomi.com/apm/samedev?appId=<id>&bottomTab=true&combine=1&h5=1&page=0&pageSize=15&ref=samedev&pageRef=top.app.market&sourcePackage=top.app.market&fromExternal=false&minacompatible=1&netStatus=1&networkStatus=1&networkType=5G&stamp=0` + 公共参数 + 签名 → `listApp`（同开发者上架应用，多数应用只返回自己）。

`GET https://app.mi.com/details?id=<pkg>` 页面里还有权限说明文案、截图、开发者等 HTML；`var qs = 'appId=' + encodeURIComponent("<appId>")` 可作 appId 兜底。

## 批量相关事实

- 分类列表 `categotyAllListApi` 的 `pageSize` 上限远高于 30：`pageSize=2000` 时单个分类一次返回约 2000 条（`categoryId=11` 拿到 1999 条），无需翻页；`pageSize=50` 时页面上限约 149 条，翻页会被截断。
- `categoryId=0` 也返回数据（全站榜样式列表），但不是完整全量。
- 元数据没有批量接口：详情、评论都是单 appId 维度，所以 N 个应用 = N×3～4 个请求。300 个应用在 `-j 10` 下约 48 秒、0 失败；建议并发 8–10、`--comments 0`。
- `updateinfo/v2` 本身支持一次提交多个包名（用逗号把 `packageName` / `packageVersionCode` / `versionCode` 对齐），脚本为了失败隔离仍按单条请求。

## 原始字段 → 脚本输出对照

`appInfo` 共 126 个字段（不同应用略有出入）。已映射到 `info` 输出的见 SKILL.md 的字段表。以下字段被有意丢弃（展示/埋点/内部状态类）：

- 广告与会员：`ads` `adType` `adFlag` `adExchangeFlag` `benefitId` `showBenefitIcon` `showOpenScreenAd` `showExternalActivityIcon` `headImage` `headerCardInfos`
- 埋点与追踪：`reportParams` `traceParams` `h5TraceParams`（`registrationNum`/`privacyUrl` 已单独取出） `position` `rId` `refPosition` `ext_apm_extraParamsSid` `exp_id` `useExpId` `traceId`
- 跳转/分发控制：`appDetailJumpInType` `v2DetailUiConfig` `isShowJumpDpDialog` `openLinkGrantCode` `grantCode` `feedbackLink` `securityTagUrl` `categoryTopUrl` `externalApkDownloadUrl` `sourceType` `operatorType` `publishType` `releaseType` `identifier` `period` `status` `needFilterInstalled`
- 展示开关：`bannerPic`（已入 `images.banner`） `briefUseIntro` `showBrief` `showClientSign` `showVideoTab` `videoId` `smallStyle` `richMedia`（已入 `flags`） `screenshot` 逗号串（已由 `media` 取代） `screenshotType` `iconTagType` `compatibilityTagList` `warnTagFlag` `iconTagType` `allowFreeDownloadMacroReplace` `isFavorite` `isLightToFull` `isIntlGame` `onlineAppIsSupportCloudPlay` `hasPersonalizeConfig` `ecologicalAppType` `appCategoryType` `closeTestStartTime` `closeTestEndTime` `dayEndRemainTimes` `updatePriority` `preDownloadTime` `userSubScribeTime` `subscribeEndTime` `subscribeOnlineTime` `subscribeOnlineTimeType` `goodCommentCount` `gameOnlineTime` `gameOpeningTime` `dayEndRemainTimes` `fitness` `filterCode` `downloadCtl`
- 下载元数据里未展开的：`obb` `dms`（扩展包，空数组） `httpdnsList` `failOverRules` `closeNetworkPriorityMode` `compressLevel` `downloadExtraParams` `downloadSource` `showDeskDynamicIcon` `useCrashEscape` `useDecompressLater` `validateManifest` `level3TagId` `channelApkId` `icon` `thumbnail` `host`（镜像已在 `download.mirrors`） `apks[].compressHash` `apks[].diffSize`（已在 `apk.diffSize`）
- 评论块里未展开的：评论对象的 `userKey/userKeyV2/toUserKey/userType(s)/toUserType(s)/commentType/businessType/curUserLike/subCommentCount/userIcon`；`rateApp.commentAble` 与 `extension.goodCount/badCount/totalCount` 已并入 `reviewSummary`；`stickComment.title` / `comment.title` 固定文案丢弃

需要这些原字段时直接改 `build_info()` 或在脚本外用 `api_detail()` 拿原始 JSON。

## oaId 是否需要真实值

实测服务端**不校验** `oaId`：固定 16 位、随机 16/32/64 位 hex、UUID 带横线、全 0、空串、完全不带该字段，
`updateinfo / search / download / detail / comments` 五个签名接口全部正常返回。

脚本因此改为每进程随机生成 16 位 hex（`os.urandom(8).hex()`），需要固定值时用环境变量 `MI_APK_OAID=<value>` 覆盖。
真实设备的 OAID 通常更长（64 位 hex 或 UUID），但对接口行为没有影响。
