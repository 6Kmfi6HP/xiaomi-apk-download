#!/usr/bin/env python3
"""mi_apk.py — Xiaomi Market (app.mi.com / app.market.xiaomi.com) APK fetcher for agents.

Subcommands:
  resolve <query...>            resolve query -> app info (JSON by default)
  url <query...>                print direct APK URL(s)
  search <keyword>              keyword search -> app list
  category <categoryId>         category listing (unsigned, includes direct apk url)
  download <query...>           resolve + download APK(s), batch capable

A <query> is one of: android package name (com.foo.bar), numeric appId, or a keyword.
Batch inputs: multiple positional queries, --file list.txt (one per line, # comments),
or --stdin. Progress goes to stderr; --json keeps stdout machine-readable.

Design notes:
  * every /apm call is signed with the MIUI Market scheme (see sign_url)
  * package name -> appId goes through updateinfo/v2 (needs packageVersionCode AND versionCode)
  * APK url = hosts[0] + apks[0].url; hosts[1] is the failover mirror
"""

import argparse
import concurrent.futures
import hashlib
import hmac as _hmac
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "1.4.1"

SALT = "good luck!"
TABLE = "leDTKhmg4MafVFp73x6djvLiHn2G9XPruARBwS0q1OzNJt8WobZsQcYyEICk5U-_"
SIGNED_KEYS = {
    "activedTimeInterval", "ad", "adExchangeFlag", "adFlag", "apkChannel", "appId",
    "bottomTab", "carrier", "clientId", "co", "count", "cpuArchitecture", "device",
    "deviceType", "digestParams", "downloadingAppInfo", "excludedAppIds", "ext_apkChannel",
    "ext_marketType", "flag", "folderName", "get", "gpId", "h5", "id", "imei",
    "installDay", "installError", "instance_id", "international", "keyword", "la",
    "launchDay", "lo", "marketVersion", "miuiBigVersionCode", "miuiBigVersionName",
    "model", "_n", "needLruCache", "network", "newUser", "oldApkHash", "oldVersionCode",
    "os", "packageName", "packageNameList", "page", "pageConfigVersion", "pageRef",
    "pageSize", "pageTag", "params", "pos", "posChain", "previousAppIds",
    "proxyTimeout", "query", "reason", "recentInstallCompleteAppInfo", "ref",
    "refPosition", "refresh", "refs", "resolution", "ro", "sco", "sdk", "searchScope",
    "shouldNativeInterceptRequest", "sid", "sla", "sourcePackage", "stamp",
    "targetVersionCode", "type", "update", "versionCode", "webResVersion",
    "zoneSuffix", "aiQuery",
}

MARKET = "https://app.market.xiaomi.com/apm"
UPDATE_INFO = "https://updateinfo.market.xiaomi.com/apm/updateinfo/v2?lo=CN"
CATEGORY = "https://app.mi.com/categotyAllListApi"
WEB_DETAIL = "https://app.mi.com/details?id="
FALLBACK_HOST = "https://fgb0.market.xiaomi.com/download/"
UA = "Dalvik/2.1.0 (Linux; U; Android 16; 2509FPN0BC Build/BP2A.250605.031.A3)"
UA_WEB = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"

# one anonymous but internally consistent MIUI device fingerprint
PROFILE = {
    "co": "CN", "la": "zh", "lo": "CN",
    "cpuArchitecture": "arm64-v8a",
    "device": "popsicle", "model": "2509FPN0BC",
    "os": "OS3.0.315.0.WPBCNXM", "osV2": "OS3.0.315.0.WPBCNXM",
    "androidVersion": "16", "sdk": "36",
    "resolution": "1200*2608", "densityDpi": "480", "densityScaleFactor": "3.0",
    "miuiBigVersionCode": "816", "miuiBigVersionName": "V816",
    "osBigVersionCode": "3", "osBigVersionName": "OS3.0",
    "marketVersion": "40007460",
    "pageConfigVersion": "18432101", "webResVersion": "3193",
    "hybridFrameworkVersion": "13170201",
    "hasGMSCore": "true", "supportedIslandVersion": "3",
}
# Anonymous advertising id. The store does not validate it (tested: fixed, random 16/32/64 hex,
# UUID, all-zeros, empty and absent all pass every signed endpoint), so a fresh random value per
# process avoids carrying a shared fingerprint. Override with MI_APK_OAID=... to pin one.
OAID = os.environ.get("MI_APK_OAID") or os.urandom(8).hex()

CAPS = {
    "ARCoreApkVersion": "-1", "childMode": "0", "clientConfigVersion": "447",
    "clientFlag": "2", "debugMode": "false", "downloadRestriction": "1",
    "downloadRestrictionMode": "0", "isMiuiLite": "false", "isSupportIsland": "true",
    "isSupportMessageBox": "true", "isSupportQuickGameInstall": "true",
    "isSupportUninstall": "true", "isTangoEnabled": "true", "minorsMode": "false",
    "needBlockWelfare": "true", "privacyCompliance": "true", "rankTypeV2": "true",
    "rustRuntimeVersion": "1.6.0", "supportAgent": "true", "supportBundle": "1",
    "supportDownloaderUpdate": "1", "supportOperateIcon": "true",
    "supportPatchVer": "0,1,2,3", "supportSmallApk": "true",
    "useExpId": "2023001,2311551,2398789,2398846,2346056,2075312,2362289,2378691,"
                "2403435,2263575,2404589,2333160,2286434,1411227,1978999,2368587,"
                "2362073,2059056",
}


class MarketError(Exception):
    pass


# --------------------------------------------------------------------------- signer

def _enc(s):
    return urllib.parse.quote(str(s), safe="")


def _query(params):
    return "&".join("%s=%s" % (_enc(k), _enc(v)) for k, v in params.items())


def _xiaomi_b64(raw):
    out = []
    i = 0
    while i + 2 < len(raw):
        b1, b2, b3 = raw[i], raw[i + 1], raw[i + 2]
        out.append(TABLE[(b1 >> 2) & 0x3F])
        out.append(TABLE[((b1 << 4) | (b2 >> 4)) & 0x3F])
        out.append(TABLE[((b2 << 2) | (b3 >> 6)) & 0x3F])
        out.append(TABLE[b3 & 0x3F])
        i += 3
    rest = len(raw) - i
    if rest == 1:
        b1 = raw[i]
        out.append(TABLE[(b1 >> 2) & 0x3F])
        out.append(TABLE[(b1 << 4) & 0x3F])
    elif rest == 2:
        b1, b2 = raw[i], raw[i + 1]
        out.append(TABLE[(b1 >> 2) & 0x3F])
        out.append(TABLE[((b1 << 4) | (b2 >> 4)) & 0x3F])
        out.append(TABLE[(b2 << 2) & 0x3F])
    return "".join(out)


def _arrange(decoded_url, nonce):
    """Reproduce the client's canonical string: host reversed then discarded, path + params kept."""
    q = decoded_url.find("?")
    url_part = decoded_url if q < 0 else decoded_url[:q]
    query = decoded_url[q + 1:] if q >= 0 and q + 1 < len(decoded_url) else ""

    builder = []
    slashes = 0
    reversing = True
    for ch in url_part:
        if ch == "/" and reversing:
            slashes += 1
            if slashes == 3:
                builder.append("\n" + ch)
                reversing = False
            else:
                builder.insert(0, ch)
        elif reversing:
            builder.insert(0, ch)
        else:
            builder.append(ch)
    builder.append("\n")

    params = [p for p in query.split("&")
              if p and not p.startswith(("_n=", "_s=", "_v="))]
    params.append("_n=" + nonce)

    plist = ""
    for index, p in enumerate(params):
        key = p.split("=", 1)[0]
        if key in SIGNED_KEYS:
            plist += key
            if index != len(params) - 1:
                plist += ";"
    params.append("_p=" + plist)
    params.sort(key=str.lower)

    for index, param in enumerate(params):
        key = param.split("=", 1)[0]
        signed = key in SIGNED_KEYS if "=" in param else True
        if not signed:
            if index == len(params) - 1 and builder and builder[-1] == "=":
                builder.pop()
            continue
        segments = param.split("=")
        builder.append(segments[0])
        for seg in segments[1:]:
            builder.append("&" + seg[::-1])
        if index != len(params) - 1:
            builder.append("=")

    joined = "".join(builder)
    return joined[joined.find("\n") + 1:]


def _signature(url, nonce):
    ts = int(nonce.split("_", 1)[0])
    arranged = _arrange(urllib.parse.unquote_plus(url), nonce)
    algo = {0: "md5", 1: "sha256", 2: "sha1", 3: "sha384"}[ts % 4]
    digest = _hmac.new((SALT + nonce).encode(), arranged.encode(), algo).digest()
    return _xiaomi_b64(digest)


def sign_url(base_url):
    nonce = "%d_%d" % (int(time.time() * 1000), random.randint(0, 999))
    sig = _signature(base_url, nonce)
    sep = "&" if "?" in base_url else "?"
    return "%s%s_n=%s&_s=%s&_v=1" % (base_url, sep, _enc(nonce), _enc(sig))


def _common_params(instance_id=None):
    p = dict(PROFILE)
    p.update(CAPS)
    p["deviceType"] = "0"
    p["network"] = "unknown"
    p["newUser"] = "false"
    p["ro"] = "unknown"
    p["activedTimeInterval"] = "1"
    p["installDay"] = "1"
    p["launchDay"] = "1"
    p["oaId"] = OAID
    p["instance_id"] = instance_id or os.urandom(8).hex()
    return p


# --------------------------------------------------------------------------- transport

def _http_get(url, timeout=30, headers=None):
    hdrs = {"User-Agent": UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _get_json(url, timeout=30, retries=4):
    last = None
    for attempt in range(retries):
        try:
            return json.loads(_http_get(url, timeout).decode("utf-8", "replace"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            last = exc
            time.sleep(0.6 * (attempt + 1) + random.random() * 0.4)
    raise MarketError("GET failed: %s (%s)" % (url.split("?")[0], last))


def _get_signed_json(base_url, timeout=30, retries=4):
    """Sign fresh on every attempt: a stale nonce is exactly what makes the server answer 400."""
    last = None
    for attempt in range(retries):
        try:
            return json.loads(_http_get(sign_url(base_url), timeout).decode("utf-8", "replace"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            last = exc
            time.sleep(0.5 * (attempt + 1) + random.random() * 0.7)
    raise MarketError("GET failed: %s (%s)" % (base_url, last))


def _post_signed_form(url, fields, timeout=30, retries=4):
    """updateinfo style: sign the url+params, then send the same fields (plus _n/_s/_v) as form body."""
    last = None
    for attempt in range(retries):
        payload = dict(fields)
        nonce = "%d_%d" % (int(time.time() * 1000), random.randint(0, 999))
        signed_url = url + ("&" if "?" in url else "?") + _query(payload)
        payload["_n"] = nonce
        payload["_s"] = _signature(signed_url, nonce)
        payload["_v"] = "1"
        req = urllib.request.Request(
            url, data=_query(payload).encode(),
            headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            last = exc
            time.sleep(0.6 * (attempt + 1) + random.random() * 0.4)
    raise MarketError("POST failed: %s (%s)" % (url.split("?")[0], last))


# --------------------------------------------------------------------------- api

def api_search(keyword, page=1):
    params = _common_params()
    params.update({
        "bottomTab": "true", "flag": "2", "feReload": "false", "isNewUI": "true",
        "ref": "input", "responseType": "1", "searchFrom": "input", "minacompatible": "1",
        "native": "1", "keyword": keyword, "renderType": "1", "pageRef": "com.miui.home",
        "showGoogleAppsType": "2", "sourcePackage": "com.miui.home", "supportSlide": "1",
        "previousFromRef": "searchSuggest", "voiceAssistVersion": "507513001",
        "suggestV": "1", "isSupportCreative": "true", "refs": "input-searchResult",
        "search_session": params["instance_id"] + str(int(time.time() * 1000)),
        "page": str(page),
    })
    data = _get_signed_json("%s/search?%s" % (MARKET, _query(params)))
    apps = []
    for block in data.get("list") or []:
        apps.extend((block.get("data") or {}).get("listApp") or [])
    return [{
        "appId": a.get("appId"), "packageName": a.get("packageName"),
        "displayName": a.get("displayName"), "versionCode": a.get("versionCode"),
        "versionName": a.get("versionName"), "size": a.get("apkSize"),
    } for a in apps]


def api_updateinfo(package_name):
    fields = _common_params()
    fields.update({
        "androidVersion": PROFILE["androidVersion"],
        "apkSource": "0", "autoUpdateEnabled": "false", "background": "false",
        "downloadRestriction": "1", "downloadRestrictionMode": "0",
        "invalidSystemPackageHash": "null", "privacyCompliance": "true",
        "rankTypeV2": "true", "showUnfitnessApp": "true", "splits": "",
        "packageName": package_name,
        "packageVersionCode": "0", "versionCode": "0",
        "oldApkHash": "", "installedByMarket": "false", "ref": "update",
        "session_id": fields["instance_id"] + str(int(time.time() * 1000)),
    })
    data = _post_signed_form(UPDATE_INFO, fields)
    apps = (data.get("listApp") or []) + (data.get("miuiApp") or [])
    for app in apps:
        if app.get("packageName") == package_name:
            return {
                "appId": app.get("appId"), "packageName": app.get("packageName"),
                "displayName": app.get("displayName"), "versionCode": app.get("versionCode"),
                "versionName": app.get("versionName"), "size": app.get("apkSize"),
                "targetSdkVersion": app.get("targetSdkVersion"),
                "ratingScoreJson": app.get("ratingScoreJson"),
                "releaseKeyHash": app.get("releaseKeyHash"),
            }
    raise MarketError("package not on xiaomi market: %s" % package_name)


def api_download_meta(app_id, package_name="", keyword=""):
    params = _common_params()
    params.update({
        "ad": "0", "appId": str(app_id), "bundleType": "main",
        "callerPackage": "com.xiaomi.market",
        "callerSignature": "88daa889de21a80bca64464243c9ede6",
        "downloadGrantType": "0", "downloadImmediately": "false",
        "launchWhenInstalled": "false", "entrance": "detail", "pageTag": "detail",
        "keyword": keyword, "pName": package_name, "packageName": package_name,
        "pageRef": "com.miui.home", "originalPageRef": "com.miui.home",
        "pos": "detailInstallBtn", "ref": "detail", "refPosition": "0",
        "refs": "input-searchResult-detail/%s" % app_id, "releaseType": "0",
        "sid": params["instance_id"] + "default",
        "senderPackageName": "com.xiaomi.market", "sourcePackage": "com.xiaomi.market",
        "supportCompressType": "1", "supportModifyUrl": "true", "supportSdm": "true",
        "supportSpeedInstall": "true", "supportCloudProfile": "true",
        "supportCloudVerify": "true", "isLightToFull": "false", "useCache": "false",
        "previousFromRef": "detailInstallBtn",
    })
    data = _get_signed_json("%s/download/%s?%s" % (MARKET, app_id, _query(params)))
    apks = data.get("apks") or []
    if not apks:
        reason = data.get("unfitnessDesc") or data.get("errorDesc") or data.get("message") or ""
        raise MarketError("no apk body for appId %s %s" % (app_id, reason))
    hosts = data.get("hosts") or []
    primary = apks[0]
    url = primary.get("url") or ""
    if not url.startswith("http"):
        url = (hosts[0] if hosts else FALLBACK_HOST).rstrip("/") + "/" + url.lstrip("/")
    mirrors = []
    for host in hosts or [FALLBACK_HOST]:
        mirror = host.rstrip("/") + "/" + (primary.get("url") or "").lstrip("/")
        if mirror not in mirrors and mirror != url:
            mirrors.append(mirror)
    return {
        "appId": data.get("id") or app_id,
        "packageName": data.get("packageName") or package_name,
        "versionName": data.get("versionName"),
        "versionCode": data.get("versionCode"),
        "size": data.get("apkSize") or primary.get("size"),
        "url": url,
        "mirrors": mirrors,
        "md5": primary.get("hash"),
        "splits": len(apks),
        "apk": {
            "type": primary.get("type"), "module": primary.get("module"),
            "compressPath": primary.get("compressUrl"),
            "compressSize": primary.get("compressSize"),
            "diffSize": primary.get("diffSize"),
        },
        "engine": {
            "useSelfEngine": data.get("useSelfEngine"),
            "useSpeedInstallV2": data.get("useSpeedInstallV2"),
            "bspatchVersion": data.get("bspatchVersion"),
            "patchThreads": (data.get("patchConfig") or {}).get("threadCount"),
            "isAfterCheckPackageMd5": data.get("isAfterCheckPackageMd5"),
            "totalDownloadSize": data.get("totalDownloadSize"),
            "compressType": data.get("compressType"),
        },
    }


def api_category(category_id, page=0, page_size=30):
    url = "%s?%s" % (CATEGORY, _query({
        "page": page, "categoryId": category_id, "pageSize": page_size}))
    data = json.loads(_http_get(url).decode("utf-8", "replace"))
    out = []
    for a in data.get("data") or []:
        apk = a.get("apk") or ""
        out.append({
            "appId": a.get("appId"), "packageName": a.get("packageName"),
            "displayName": a.get("displayName"),
            "size": a.get("apkSize"),
            "direct_url": (FALLBACK_HOST + apk) if apk else None,
        })
    return out


def api_web_appid(package_name):
    html = _http_get(WEB_DETAIL + urllib.parse.quote(package_name),
                     headers={"User-Agent": UA_WEB}).decode("utf-8", "replace")
    match = re.search(r'encodeURIComponent\("(\d+)"\)', html)
    return int(match.group(1)) if match else None


THUMB = "https://sf0.market.xiaomi.com/thumbnail/"


def _obj(value):
    """Some appInfo fields arrive as JSON-encoded strings instead of objects."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            return json.loads(value)
        except ValueError:
            return {}
    return {}


def _thumb(path, spec="l720q80"):
    if not path:
        return None
    if path.startswith("http"):
        return path
    return "%s%s/%s" % (THUMB, spec, path.lstrip("/"))


def api_detail(app_id, package_name=""):
    """Full store detail: /apm/app/tabs/basicInfo/{appId} -> appInfo + tab data (brief, media)."""
    params = _common_params()
    params.update({
        "bottomTab": "true", "feReload": "false", "isNewUI": "true", "ref": "detail",
        "minacompatible": "1", "native": "1", "entrance": "detail", "pageTag": "detail",
        "bundleType": "main", "pageRef": "com.miui.home", "originalPageRef": "com.miui.home",
        "sourcePackage": "com.xiaomi.market", "senderPackageName": "com.xiaomi.market",
        "callerPackage": "com.xiaomi.market",
        "callerSignature": "88daa889de21a80bca64464243c9ede6",
        "previousFromRef": "searchResult", "suggestV": "1", "supportSlide": "1",
        "pos": "detailInstallBtn", "sid": params["instance_id"] + "default",
        "packageName": package_name, "oldVersionCode": "0", "releaseType": "0",
        "refs": "input-searchResult-detail/%s" % app_id,
        "supportH5": "2", "supportBetaApp": "true", "supportGameLottery": "true",
        "supportCorpInternal": "true", "supportSmallApk": "true",
        "safeModeCheck": "false", "safeModeType": "0",
        "gameCenterVersionCode": "135100100", "minaPlatformVersion": "13170003",
        "voiceAssistVersion": "507513001", "personalAssistantVersion": "253081",
    })
    return _get_signed_json("%s/app/tabs/basicInfo/%s?%s" % (MARKET, app_id, _query(params)))


def _detail_tab(detail):
    tabs = detail.get("detailTabList") or []
    for tab in tabs:
        if tab.get("type") == "detailTabAppInfo":
            return tab.get("data") or {}
    return (tabs[0].get("data") or {}) if tabs else {}


def api_comments(app_id, version_code, count=20, page=0, max_comment_id=0, level=0):
    level = _level_value(level)
    """User reviews + score histogram from /apm/usercomment/app/listV2."""
    params = _common_params()
    params.update({
        "bottomTab": "true", "feReload": "false", "isNewUI": "true",
        "sourcePackage": "top.app.market",
        "previousFromRef": "detail/%s" % app_id,
        "count": str(count), "itemId": str(app_id),
        "versionCode": str(version_code or 0), "oldVersionCode": str(version_code or 0),
        "native": "1", "maxCommentId": str(max_comment_id), "page": str(page),
        "commentLevel": str(level), "pageRef": "top.app.market", "supportSlide": "1",
        "suggestV": "1", "minacompatible": "1",
    })
    data = _get_signed_json("%s/usercomment/app/listV2?%s" % (MARKET, _query(params)))
    comments, histogram, summary = [], {}, {}
    for block in data.get("list") or []:
        kind = block.get("type")
        body = block.get("data") or {}
        if kind == "ratingsAndReviews":
            histogram = {str(i): body.get("point%dCount" % i) for i in range(1, 6)}
            histogram["score"] = body.get("score")
            histogram["totalCount"] = body.get("totalCount")
        elif kind == "extension":
            summary["good"] = body.get("goodCount")
            summary["bad"] = body.get("badCount")
            summary["total"] = body.get("totalCount")
        elif kind == "rateApp":
            summary["canComment"] = body.get("commentAble")
        elif kind in ("comment", "stickComment"):
            main = body.get("main") or body
            if not main.get("content"):
                continue
            comments.append({
                "id": main.get("id"),
                "user": main.get("userName"),
                "content": main.get("content"),
                "score": main.get("score"),
                "likes": main.get("likeCount"),
                "replies": main.get("subCommentCount"),
                "versionName": main.get("versionName"),
                "versionCode": main.get("versionCode"),
                "timeStr": main.get("updateTimeStr"),
                "time": main.get("updateTime"),
                "type": main.get("commentType"),
                "pinned": kind == "stickComment",
            })
    return {"comments": comments, "rating": histogram, "summary": summary,
            "hasMore": data.get("hasMore"), "nextMaxCommentId": data.get("recentMinCommentId")}


def fetch_reviews(app_id, version_code, want=20, level=0, max_pages=12):
    """Page through usercomment until `want` reviews are collected."""
    level = _level_value(level)
    collected, seen, page, cursor = [], set(), 0, 0
    rating, summary, has_more = {}, {}, False
    while page < max_pages and len(collected) < want:
        batch = api_comments(app_id, version_code, count=min(20, max(want, 8)),
                             page=page, max_comment_id=cursor, level=level)
        if not rating and batch.get("rating"):
            rating = batch["rating"]
        if not summary and batch.get("summary"):
            summary = batch["summary"]
        fresh = 0
        for c in batch.get("comments") or []:
            if c["id"] in seen:
                continue
            seen.add(c["id"])
            collected.append(c)
            fresh += 1
        has_more = bool(batch.get("hasMore"))
        cursor = batch.get("nextMaxCommentId") or 0
        if not fresh or not has_more or not cursor:
            break
        page += 1
    return {"comments": collected[:want] if want else collected,
            "rating": rating, "summary": summary, "hasMore": has_more,
            "nextMaxCommentId": cursor or None, "fetched": len(collected)}


_CN_STOP = set("的了是在有和就不也都这那你我他她它们个上下来去到说很吗呢吧啊呀哦嗯"
               "差评好评五星一星二星三星四星满分"
               "一要会能可还但而所以因为如果虽然然后或者以及自己现在什么怎么可以一下这个那个"
               "没有不是就是还是但是问题时候感觉比较真的东西")
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9_.+-]{2,}")


def _grams(texts, top=12, min_count=2):
    from collections import Counter
    counter = Counter()
    for text in texts:
        if not text:
            continue
        for seg in re.split(r"[^\u4e00-\u9fa5A-Za-z0-9]+", text):
            for size in (2, 3, 4):
                for i in range(len(seg) - size + 1):
                    gram = seg[i:i + size]
                    if all(ch in _CN_STOP for ch in gram):
                        continue
                    counter[gram] += 1
        for word in _LATIN.findall(text):
            counter[word.lower()] += 1
    kept = []
    for gram, count in sorted(counter.items(), key=lambda kv: (-kv[1], -len(kv[0]))):
        if count < min_count:
            break
        if any(gram != other and gram in other for other, _ in kept):
            continue
        kept.append((gram, count))
        if len(kept) >= top:
            break
    return [{"term": g, "count": c} for g, c in kept]


def analyze_reviews(comments, total=None):
    """Everything an agent needs for review-level judgement: distribution, versions, themes."""
    texts = [c.get("content") or "" for c in comments]
    scores = [c.get("score") or 0 for c in comments]
    dist = {str(i): scores.count(i) for i in range(1, 6)}
    by_version = {}
    for c in comments:
        key = c.get("versionName") or "unknown"
        bucket = by_version.setdefault(key, {"count": 0, "sum": 0, "bad": 0})
        bucket["count"] += 1
        bucket["sum"] += c.get("score") or 0
        if (c.get("score") or 0) <= 2:
            bucket["bad"] += 1
    for bucket in by_version.values():
        bucket["avgScore"] = round(bucket["sum"] / bucket["count"], 2) if bucket["count"] else 0
        del bucket["sum"]
    lengths = [len(t) for t in texts if t]
    times = [c.get("time") for c in comments if c.get("time")]
    return {
        "sampled": len(comments),
        "available": total,
        "scoreDist": dist,
        "avgScore": round(sum(scores) / len(scores), 2) if scores else None,
        "avgLength": round(sum(lengths) / len(lengths), 1) if lengths else None,
        "newest": _iso(max(times)) if times else None,
        "oldest": _iso(min(times)) if times else None,
        "byVersion": by_version,
        "praiseKeywords": _grams([c.get("content") or "" for c in comments
                                  if (c.get("score") or 0) >= 4]),
        "complaintKeywords": _grams([c.get("content") or "" for c in comments
                                     if (c.get("score") or 0) <= 2]),
    }


def _iso(ms):
    if not ms:
        return None
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(int(ms) / 1000.0))
    except (ValueError, OSError):
        return None


def build_info(query, comment_count=10, comment_level=0):
    """Everything the store exposes for one app: identity, catalog, ratings, media, reviews, download."""
    meta = resolve_full(query)
    app_id = meta["appId"]
    pkg = meta.get("packageName") or ""
    detail = api_detail(app_id, pkg)
    app_info = detail.get("appInfo") or {}
    if not app_info.get("appId"):
        raise MarketError("detail unavailable for appId %s (%s)" % (
            app_id, detail.get("errorMessage") or "not listed"))
    tab = _detail_tab(detail)
    brief = tab.get("detailTabBriefShow") or {}

    media = []
    for item in tab.get("detailVideoAndScreenshotList") or []:
        if item.get("type") == 0 and item.get("screenshot"):
            media.append({"type": "image", "url": _thumb(item["screenshot"])})
        elif item.get("url") or item.get("videoUrl"):
            media.append({"type": "video", "url": item.get("url") or item.get("videoUrl"),
                          "cover": _thumb(item.get("videoCover") or item.get("cover"))})

    dev_info = app_info.get("developerInfo") or {}
    extra = app_info.get("extraData") or {}
    tags = [t.get("tagName") for t in (app_info.get("appTags") or []) if t.get("tagName")]

    # usesPermissions is sometimes a JSON-encoded array string, sometimes a real list
    perms = app_info.get("usesPermissions") or []
    if isinstance(perms, str):
        try:
            perms = json.loads(perms)
        except ValueError:
            perms = [p.strip() for p in perms.split(",") if p.strip()]
    if not isinstance(perms, list):
        perms = []
    seen_perms, ordered_perms = set(), []
    for p in perms:
        if isinstance(p, str) and p not in seen_perms:
            seen_perms.add(p)
            ordered_perms.append(p)
    perms = ordered_perms

    info = {
        "query": query,
        "appId": app_id,
        "packageName": app_info.get("packageName") or pkg,
        "displayName": app_info.get("displayName"),
        "versionName": app_info.get("versionName") or meta.get("versionName"),
        "versionCode": app_info.get("versionCode") or meta.get("versionCode"),
        "apkSize": app_info.get("apkSize") or meta.get("size"),
        "icon": _thumb(app_info.get("icon"), "l144q80"),
        "publisher": {
            "name": app_info.get("publisherName") or dev_info.get("publisherName"),
            "developerId": app_info.get("developerId") or dev_info.get("developerId"),
        },
        "category": {
            "level1": app_info.get("level1CategoryName"),
            "level2": app_info.get("level2CategoryName"),
            "tags": tags,
        },
        "brief": app_info.get("briefShow") or brief.get("briefShow"),
        "description": brief.get("introduction"),
        "changeLog": brief.get("changeLog"),
        "updateTime": _iso(app_info.get("updateTime") or brief.get("updateTime")),
        "firstRelease": _iso(app_info.get("createTime")),
        "ageClassification": app_info.get("ageClassification"),
        "registrationNum": app_info.get("registrationNum")
            or (app_info.get("h5TraceParams") or {}).get("registrationNum"),
        "privacyUrl": extra.get("privacyUrl"),
        "releaseKeyHash": app_info.get("releaseKeyHash"),
        "security": app_info.get("securityInfo") or {},
        "downloadCount": app_info.get("downloadCount"),
        "rating": {
            "score": app_info.get("ratingScore"),
            "scoreByRegion": app_info.get("ratingScoreJson"),
            "count": app_info.get("ratingTotalCount"),
            "commentScore": app_info.get("commentScore"),
        },
        "permissions": perms,
        "media": media,
        "download": {
            "url": meta.get("url"),
            "mirrors": meta.get("mirrors") or [],
            "size": meta.get("size"),
            "md5": meta.get("md5"),
            "splits": meta.get("splits"),
        },
        "type": app_info.get("appTypehood"),
        "chart": app_info.get("categoryTop"),
        "certification": {
            "goldLabel": _obj(app_info.get("goldLabelConfig")).get("text"),
            "ccrc": bool(app_info.get("ccrcLabel")),
        },
        "flags": {
            "isSafe": app_info.get("isSafe"),
            "hasPrivacyRisk": app_info.get("hasPrivacyRisk"),
            "downloadable": app_info.get("downloadable"),
            "downloadDisable": app_info.get("downloadDisable"),
            "unfitnessType": app_info.get("unfitnessType"),
            "isSystemApp": app_info.get("isSystemApp"),
            "richMedia": app_info.get("richMedia"),
            "standaloneApp": app_info.get("standaloneApp"),
            "supportMinorsMode": app_info.get("supportMinorsMode"),
            "ageLimitPopUp": app_info.get("ageLimitPopUp"),
            "isForbidDownloadOnChild": app_info.get("isForbidDownloadOnChild"),
            "seniorsApk": app_info.get("seniorsApk"),
        },
        "securityTags": [t.get("title") for t in (app_info.get("securityTagList") or [])
                         if t.get("title")],
        "suitableType": app_info.get("suitableType"),
        "subscribe": {
            "num": app_info.get("subscribeNum"),
            "state": app_info.get("subscribeState"),
        },
        "sizeDetail": {
            "apkSizeV2": app_info.get("apkSizeV2"),
            "dynamicApkSize": app_info.get("dynamicApkSize"),
            "smallApkSize": app_info.get("smallApkSize"),
            "appendSize": app_info.get("appendSize"),
        },
        "images": {
            "hdIcon": _thumb(_obj(app_info.get("hdIcon")).get("main"), "l144q80"),
            "banner": _thumb(app_info.get("bannerPic")),
        },
        "categoryIds": {
            "intl": app_info.get("intlCategoryId"),
            "level1": app_info.get("level1CategoryId"),
            "level2": app_info.get("level2CategoryId"),
            "level1V2": app_info.get("level1CategoryIdV2"),
            "level2V2": app_info.get("level2CategoryIdV2"),
        },
        "targetSdkVersion": meta.get("targetSdkVersion"),
        "apk": meta.get("apk") or {},
        "engine": meta.get("engine") or {},
        "permissionIds": [int(x) for x in str(brief.get("permissionIds") or "").split(",")
                          if x.strip().isdigit()],
    }
    if comment_count:
        review = fetch_reviews(app_id, info["versionCode"], want=comment_count,
                               level=comment_level)
        info["rating"]["histogram"] = {k: v for k, v in (review.get("rating") or {}).items()
                                       if k not in ("score", "totalCount")}
        info["comments"] = review.get("comments") or []
        info["reviewSummary"] = review.get("summary") or {}
        info["analysis"] = analyze_reviews(
            info["comments"],
            (review.get("rating") or {}).get("totalCount") or info["rating"].get("count"))
    return info


# --------------------------------------------------------------------------- resolve

def resolve_query(query):
    """query -> {appId, packageName, displayName, versionCode, versionName, size, source}"""
    query = query.strip()
    if not query:
        raise MarketError("empty query")
    if query.isdigit():
        info = {"appId": int(query), "packageName": "", "displayName": "",
                "versionCode": None, "versionName": None, "size": None, "source": "appId"}
        return info
    if "." in query:
        try:
            info = api_updateinfo(query)
            info["source"] = "updateinfo"
        except MarketError:
            app_id = api_web_appid(query)
            if not app_id:
                raise
            info = {"appId": app_id, "packageName": query, "displayName": "",
                    "versionCode": None, "versionName": None, "size": None,
                    "source": "web"}
        return info
    apps = api_search(query)
    if not apps:
        raise MarketError("no search results: %s" % query)
    hit = next((a for a in apps
                if (a.get("displayName") or "").split("-")[0].strip() == query), apps[0])
    hit["source"] = "search"
    return hit


def resolve_full(query):
    """resolve + download meta, one round trip to the signed download endpoint."""
    info = resolve_query(query)
    meta = api_download_meta(info["appId"], info.get("packageName") or "", keyword=query)
    merged = dict(info)
    merged.update({k: v for k, v in meta.items() if v not in (None, "", [])})
    merged["query"] = query
    return merged


# --------------------------------------------------------------------------- download

def _human_mb(n):
    return "%.2f MB" % ((n or 0) / 1048576.0)


def _download_one(url, mirrors, out_path, expected_md5=None, expected_size=None,
                  timeout=120, log=None):
    log = log or (lambda *_: None)
    sources = [url] + [m for m in mirrors if m != url]
    last_error = None
    for server in sources:
        for attempt in range(3):
            try:
                resume_at = os.path.getsize(out_path) if os.path.exists(out_path) else 0
                if expected_size and resume_at >= expected_size:
                    resume_at = 0
                headers = {"User-Agent": UA}
                if resume_at:
                    headers["Range"] = "bytes=%d-" % resume_at
                req = urllib.request.Request(server, headers=headers)
                md5 = hashlib.md5()
                if resume_at:
                    with open(out_path, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            md5.update(chunk)
                mode = "ab" if resume_at else "wb"
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    total = int(resp.headers.get("Content-Length") or 0) + resume_at
                    done = resume_at
                    with open(out_path, mode) as fh:
                        for chunk in iter(lambda: resp.read(1 << 20), b""):
                            fh.write(chunk)
                            md5.update(chunk)
                            done += len(chunk)
                            if done % (16 << 20) < (1 << 20):
                                log("  %.1f / %.1f MB" % (done / 1048576, total / 1048576))
                size = os.path.getsize(out_path)
                with open(out_path, "rb") as fh:
                    magic = fh.read(2)
                if magic != b"PK":
                    last_error = MarketError("not an apk (magic=%r)" % magic)
                    os.remove(out_path)
                    continue
                digest = md5.hexdigest()
                if expected_size and size != int(expected_size):
                    last_error = MarketError("size %s != %s" % (size, expected_size))
                    continue
                if expected_md5 and digest != expected_md5.lower():
                    last_error = MarketError("md5 %s != %s" % (digest, expected_md5))
                    continue
                return {"path": os.path.abspath(out_path), "size": size, "md5": digest,
                        "url": server}
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                time.sleep(1.0 * (attempt + 1))
    raise MarketError("download failed: %s" % last_error)


def download_item(query, out_dir, force=False, url_only=False, log=None):
    log = log or (lambda *_: None)
    record = {"query": query, "status": "failed", "appId": None, "packageName": None,
              "displayName": None, "versionName": None, "versionCode": None,
              "size": None, "path": None, "md5": None, "url": None, "error": None,
              "skipped": False}
    try:
        meta = resolve_full(query)
        record.update({
            "appId": meta.get("appId"), "packageName": meta.get("packageName"),
            "displayName": meta.get("displayName"), "versionName": meta.get("versionName"),
            "versionCode": meta.get("versionCode"), "size": meta.get("size"),
            "url": meta.get("url"),
        })
        if url_only:
            record["status"] = "url"
            return record
        pkg = meta.get("packageName") or str(meta.get("appId"))
        ver = meta.get("versionName") or "unknown"
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "%s_%s.apk" % (pkg, ver))
        if force and os.path.exists(out_path):
            os.remove(out_path)
        if os.path.exists(out_path) and meta.get("size") and \
                os.path.getsize(out_path) == int(meta["size"]):
            digest = hashlib.md5()
            with open(out_path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            if not meta.get("md5") or digest.hexdigest() == meta["md5"].lower():
                record.update({"status": "ok", "path": os.path.abspath(out_path),
                               "md5": digest.hexdigest(), "size": meta["size"],
                               "skipped": True})
                return record
            os.remove(out_path)
        log("%s (%s) -> %s" % (pkg, ver, _human_mb(meta.get("size"))))
        got = _download_one(meta["url"], meta.get("mirrors") or [], out_path,
                            expected_md5=meta.get("md5"),
                            expected_size=meta.get("size"), log=log)
        record.update({"status": "ok", "path": got["path"], "md5": got["md5"],
                       "size": got["size"]})
    except (MarketError, KeyError, ValueError) as exc:
        record["error"] = str(exc)
    return record


# --------------------------------------------------------------------------- cli

def _collect_queries(args):
    queries = list(args.queries or [])
    if args.file:
        for line in open(args.file, encoding="utf-8"):
            line = line.split("#", 1)[0].strip()
            if line:
                queries.append(line)
    if args.stdin:
        for line in sys.stdin:
            line = line.split("#", 1)[0].strip()
            if line:
                queries.append(line)
    seen, unique = set(), []
    for q in queries:
        if q not in seen:
            seen.add(q)
            unique.append(q)
    return unique


def _emit(payload, as_json, plain_lines=None):
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif plain_lines is not None:
        print("\n".join(plain_lines))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def cmd_resolve(args):
    items = []
    for query in _collect_queries(args):
        try:
            meta = resolve_full(query)
            items.append({"query": query, "status": "ok", "appId": meta.get("appId"),
                          "packageName": meta.get("packageName"),
                          "displayName": meta.get("displayName"),
                          "versionName": meta.get("versionName"),
                          "versionCode": meta.get("versionCode"),
                          "size": meta.get("size"), "md5": meta.get("md5"),
                          "url": meta.get("url")})
        except MarketError as exc:
            items.append({"query": query, "status": "failed", "error": str(exc)})
    _emit({"ok": all(i["status"] == "ok" for i in items), "items": items}, args.json)
    return 0 if all(i["status"] == "ok" for i in items) else 1


def cmd_url(args):
    items, lines = [], []
    for query in _collect_queries(args):
        try:
            meta = resolve_full(query)
            items.append({"query": query, "status": "ok", "url": meta.get("url"),
                          "packageName": meta.get("packageName"),
                          "versionName": meta.get("versionName")})
            lines.append(meta.get("url"))
        except MarketError as exc:
            items.append({"query": query, "status": "failed", "error": str(exc)})
    if args.json:
        _emit({"ok": all(i["status"] == "ok" for i in items), "items": items}, True)
    else:
        print("\n".join(lines))
    return 0 if all(i["status"] == "ok" for i in items) else 1


def cmd_search(args):
    apps = api_search(args.keyword, page=args.page)
    if args.json:
        _emit({"ok": True, "keyword": args.keyword, "items": apps}, True)
    else:
        for a in apps:
            print("%-10s %-32s %s" % (a.get("appId"), a.get("packageName"), a.get("displayName")))
    return 0


def cmd_category(args):
    apps = api_category(args.category_id, page=args.page, page_size=args.size)
    if args.json:
        _emit({"ok": True, "categoryId": args.category_id, "items": apps}, True)
    else:
        for a in apps:
            print("%-10s %-38s %s" % (a.get("appId"), a.get("packageName"), a.get("displayName")))
    return 0


def cmd_download(args):
    queries = _collect_queries(args)
    if not queries:
        raise SystemExit("no queries: pass names/appIds, --file, or --stdin")
    out_dir = args.out_dir
    results = []
    errors = []

    def log_for(query):
        return lambda msg: print("[%s] %s" % (query, msg), file=sys.stderr)

    if args.jobs <= 1:
        for query in queries:
            results.append(download_item(query, out_dir, args.force, args.url_only,
                                         log_for(query)))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(download_item, q, out_dir, args.force, args.url_only,
                                   log_for(q)): q for q in queries}
            for fut in concurrent.futures.as_completed(futures):
                results.append(fut.result())

    order = {q: i for i, q in enumerate(queries)}
    results.sort(key=lambda r: order.get(r["query"], 99))
    if args.json:
        _emit({"ok": all(r["status"] in ("ok", "url") for r in results),
               "outDir": os.path.abspath(out_dir) if not args.url_only else None,
               "items": results}, True)
    else:
        for r in results:
            if r["status"] == "ok":
                tag = "SKIP" if r.get("skipped") else "OK  "
                print("%s %-34s %-12s %s  %s" % (tag, r["packageName"], r["versionName"],
                                                 _human_mb(r["size"]), r["path"]))
            elif r["status"] == "url":
                print("URL  %-34s %s" % (r["packageName"] or r["query"], r["url"]))
            else:
                print("FAIL %-34s %s" % (r["query"], r["error"]))
                errors.append(r)
    return 0 if not errors else 1


def _category_queries(category_id, pages, page_size, seen):
    out = []
    for page in range(pages):
        for app in api_category(category_id, page=page, page_size=page_size):
            pkg = app.get("packageName")
            if pkg and pkg not in seen:
                seen.add(pkg)
                out.append(pkg)
    return out


def cmd_info(args):
    seen = set()
    queries = []
    for q in _collect_queries(args):
        if q not in seen:
            seen.add(q)
            queries.append(q)
    if getattr(args, "category", None) is not None:
        queries.extend(_category_queries(args.category, args.category_pages,
                                         args.page_size, seen))
    if getattr(args, "limit", None):
        queries = queries[:args.limit]
    if not queries:
        raise SystemExit("no queries: pass names/appIds, --file, --stdin, or --category")

    def one(query):
        try:
            info = build_info(query, comment_count=args.comments,
                              comment_level=args.level)
            info["status"] = "ok"
            return info
        except Exception as exc:  # one bad app must not abort the batch
            return {"query": query, "status": "failed", "error": "%s: %s" % (
                type(exc).__name__, exc)}

    items = []
    total = len(queries)
    started = time.time()
    if args.jobs <= 1:
        for i, query in enumerate(queries, 1):
            items.append(one(query))
            if total > 20 and (i % 10 == 0 or i == total):
                print("[%d/%d] %.1fs" % (i, total, time.time() - started), file=sys.stderr)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(one, q): q for q in queries}
            done = 0
            for fut in concurrent.futures.as_completed(futures):
                items.append(fut.result())
                done += 1
                if total > 20 and (done % 10 == 0 or done == total):
                    print("[%d/%d] %.1fs" % (done, total, time.time() - started), file=sys.stderr)
        order = {q: i for i, q in enumerate(queries)}
        items.sort(key=lambda r: order.get(r.get("query"), 10 ** 9))

    ok = all(i["status"] == "ok" for i in items)
    n_ok = sum(1 for i in items if i["status"] == "ok")
    if total > 20 or args.jsonl or args.out:
        print("done: %d/%d ok in %.1fs" % (n_ok, total, time.time() - started),
              file=sys.stderr)

    if args.jsonl:
        lines = [json.dumps(i, ensure_ascii=False, separators=(",", ":")) for i in items]
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            print("wrote %d records -> %s" % (len(lines), args.out), file=sys.stderr)
        else:
            print("\n".join(lines))
        return 0 if ok else 1

    payload = items[0] if len(items) == 1 and ok and not args.multi else {"ok": ok, "items": items}
    text = json.dumps(payload, ensure_ascii=False,
                      separators=(",", ":") if args.compact else None,
                      indent=None if args.compact else 2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print("wrote %d records -> %s" % (len(items), args.out), file=sys.stderr)
    else:
        print(text)
    return 0 if ok else 1


def _level_value(level):
    """0 all, 1 good (4-5 stars), 2 bad (1-3 stars)."""
    if isinstance(level, int):
        return level
    table = {"all": 0, "0": 0, "good": 1, "1": 1, "positive": 1,
             "bad": 2, "2": 2, "negative": 2}
    return table.get(str(level).lower(), 0)


def cmd_comments(args):
    level = _level_value(args.level)
    items = []
    for query in _collect_queries(args):
        try:
            meta = resolve_query(query)
            if args.max_id:
                review = api_comments(meta["appId"], meta.get("versionCode"),
                                      count=args.count, page=args.page,
                                      max_comment_id=args.max_id, level=level)
            else:
                review = fetch_reviews(meta["appId"], meta.get("versionCode"),
                                       want=args.count, level=level)
            comments = review.get("comments") or []
            items.append({"query": query, "status": "ok",
                          "packageName": meta.get("packageName"),
                          "appId": meta["appId"],
                          "rating": review.get("rating"),
                          "summary": review.get("summary"),
                          "hasMore": review.get("hasMore"),
                          "nextMaxCommentId": review.get("nextMaxCommentId"),
                          "analysis": analyze_reviews(
                              comments, (review.get("rating") or {}).get("totalCount")),
                          "comments": comments})
        except MarketError as exc:
            items.append({"query": query, "status": "failed", "error": str(exc)})
    ok = all(i["status"] == "ok" for i in items)
    if args.json:
        print(json.dumps({"ok": ok, "items": items}, ensure_ascii=False, indent=2))
    else:
        for item in items:
            if item["status"] != "ok":
                print("FAIL %-30s %s" % (item["query"], item["error"]))
                continue
            rating = item.get("rating") or {}
            analysis = item.get("analysis") or {}
            print("== %s  score=%s  total=%s  %s" % (
                item["packageName"], rating.get("score"), rating.get("totalCount"),
                " ".join("%s★=%s" % (k, rating.get(k)) for k in "12345" if rating.get(k))))
            if analysis.get("sampled"):
                print("   sampled=%s avgScore=%s avgLen=%s  newest=%s" % (
                    analysis["sampled"], analysis.get("avgScore"),
                    analysis.get("avgLength"), analysis.get("newest")))
                if analysis.get("complaintKeywords"):
                    print("   complaints: " + ", ".join(
                        "%s(%d)" % (k["term"], k["count"])
                        for k in analysis["complaintKeywords"][:8]))
                if analysis.get("praiseKeywords"):
                    print("   praise:     " + ", ".join(
                        "%s(%d)" % (k["term"], k["count"])
                        for k in analysis["praiseKeywords"][:8]))
            for c in item["comments"]:
                print("  %s★ %-10s %-8s %s" % (c.get("score"), c.get("user"),
                                               c.get("timeStr"), (c.get("content") or "")
                                               .replace("\n", " ")[:80]))
    return 0 if ok else 1


def build_parser():
    parser = argparse.ArgumentParser(
        prog="mi_apk", description="Xiaomi Market APK resolver/downloader for agents")
    parser.add_argument("--version", action="version", version="mi_apk " + VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_batch(p, with_out_dir=True):
        p.add_argument("queries", nargs="*", help="package name, appId, or keyword")
        p.add_argument("--file", help="file with one query per line (# comments allowed)")
        p.add_argument("--stdin", action="store_true", help="read queries from stdin")
        p.add_argument("--json", action="store_true", help="machine-readable stdout")
        if with_out_dir:
            p.add_argument("-o", "--out-dir", default=".", help="output directory")
            p.add_argument("-j", "--jobs", type=int, default=1, help="parallel downloads")
            p.add_argument("--force", action="store_true", help="re-download existing files")
            p.add_argument("--url-only", action="store_true", help="skip the download")

    add_batch(sub.add_parser("resolve", help="resolve queries to app info"))
    add_batch(sub.add_parser("url", help="print direct apk urls"))
    add_batch(sub.add_parser("download", help="download apks (batch capable)"))

    p_search = sub.add_parser("search", help="keyword search")
    p_search.add_argument("keyword")
    p_search.add_argument("--page", type=int, default=1)
    p_search.add_argument("--json", action="store_true")

    p_cat = sub.add_parser("category", help="category listing (unsigned)")
    p_cat.add_argument("category_id", type=int)
    p_cat.add_argument("--page", type=int, default=0)
    p_cat.add_argument("--size", type=int, default=30)
    p_cat.add_argument("--json", action="store_true")

    p_info = sub.add_parser("info", help="full store metadata + reviews + download link")
    p_info.add_argument("queries", nargs="*")
    p_info.add_argument("--file", help="file with one query per line")
    p_info.add_argument("--stdin", action="store_true")
    p_info.add_argument("--json", action="store_true", help="accepted for symmetry; JSON is default")
    p_info.add_argument("--compact", action="store_true", help="single-line JSON")
    p_info.add_argument("--multi", action="store_true", help="always wrap in {ok, items}")
    p_info.add_argument("--comments", type=int, default=10,
                        help="how many reviews to embed with analysis (0=skip)")
    p_info.add_argument("--level", default="all",
                        help="review filter: all|good|bad (info & comments)")
    p_info.add_argument("-j", "--jobs", type=int, default=1, help="parallel workers")
    p_info.add_argument("--jsonl", action="store_true", help="one JSON object per line")
    p_info.add_argument("--out", help="write results to this file instead of stdout")
    p_info.add_argument("--category", type=int, default=None,
                        help="also pull package names from this category listing")
    p_info.add_argument("--category-pages", type=int, default=1, help="category pages to read")
    p_info.add_argument("--page-size", type=int, default=50, help="category page size")
    p_info.add_argument("--limit", type=int, default=None, help="cap number of apps")

    p_com = sub.add_parser("comments", help="user reviews + score histogram")
    p_com.add_argument("queries", nargs="*")
    p_com.add_argument("--file")
    p_com.add_argument("--stdin", action="store_true")
    p_com.add_argument("--json", action="store_true")
    p_com.add_argument("-n", "--count", type=int, default=20, help="how many reviews to collect")
    p_com.add_argument("--level", default="all", help="all|good|bad")
    p_com.add_argument("--page", type=int, default=0)
    p_com.add_argument("--max-id", type=int, default=0, help="paging cursor (nextMaxCommentId)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    handlers = {
        "resolve": cmd_resolve, "url": cmd_url, "search": cmd_search,
        "category": cmd_category, "download": cmd_download,
        "info": cmd_info, "comments": cmd_comments,
    }
    try:
        return handlers[args.command](args)
    except MarketError as exc:
        print("error: %s" % exc, file=sys.stderr)
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
