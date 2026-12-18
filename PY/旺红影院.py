# coding=utf-8
"""
旺红影视（www.wanghonghulan.com）Spider，MacCMS HTML。

① 站点形态
分类 /movtype/{tid}/{pg}.html，详情 /movdetail/{id}.html，
播放 /movplay/{id}/{源}/{集}.html。站點新增 Edge Node JS 挑戰
（ui-uam-box/ge_ua_p，2026-12-18 實測全站攔截），直連失敗走
WebView 過盾（技能包方案，真頁判據 li_img/movdetail/movplay）。

② 播放鏈路
movplay 頁 iframe player.html?v=HEX → /proxy/{HEX} JSON 直鏈
（douyinvod mp4，禁帶 Referer），播放時現取。

③ 列表解析手法
li_img/li_text 卡片，跳過熱搜導航。

④ 分類手法
電影/連續劇/綜藝/動漫/短劇，子分類作類型篩選替換 tid。

⑤ 典型故障與定位
- 全空看 [wanghong] cf stage 日誌；搜索另有人機驗證 permit cookie。
- 換域 extend 傳 {"host":...}（未實作時改 MAIN）。

⑥ 約束
搜索關鍵詞原樣傳站；header 回 dict；日志只打 stage。
"""
import re
import time
import base64
import json as _json
json = _json
import html as _html
from urllib.parse import quote, urlparse, parse_qs, urlsplit
import threading

try:
    from base.spider import Spider as BaseSpider
except Exception:  # pragma: no cover
    class BaseSpider(object):
        def fetch(self, *a, **k):
            return None

        def post(self, *a, **k):
            return None


UA = ("Mozilla/5.0 (Linux; Android 14; 22127RK46C/Pixel5) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")

MAIN = "https://www.wanghonghulan.com"

# ---- 主分类（零网络，静态硬编码）----
MAIN_CATS = [
    ("A2SQSSe417LaA", "电影"),
    ("A3t4CRt0cYsop", "连续剧"),
    ("A0d2hF43NnSRb", "综艺"),
    ("A23gREJ3qWKE1", "动漫"),
    ("A4gYEuZ3j7vZk", "短剧"),
]

# ---- 子分类作为「类型」筛选组（本身是独立 movtype id，选中即替换请求 tid）----
SUB_MOVIE = [
    ("A0EIg0j4IHPj6", "悬疑片"), ("A1ewPzy1EHvOC", "动作片"),
    ("A35a9zD3SPZhm", "爱情片"), ("A4WDtyS2xv5ju", "科幻片"),
    ("A1GCOld1FGQvk", "恐怖片"), ("A2gq8ks0CHj5L", "喜剧片"),
    ("A47Tsk70X1CWn", "剧情片"), ("A2cknOl4b6SKH", "动画片"),
    ("A43OXO03uIFNa", "邵氏片"),
]
SUB_SERIES = [
    ("A0rSNXI4IyvUU", "大陆剧"), ("A2I67WX04400e", "港剧"),
    ("A3ijrVm1hosFd", "台剧"), ("A1ar4dr4fBoY0", "美剧"),
    ("A2E0mAQ1ibhUc", "泰剧"), ("A0nN2BB1tRiJ4", "日剧"),
    ("A3eeW9f1o0bJ6", "韩剧"),
]


class Spider(BaseSpider):

    # ===================== 生命周期 =====================
    def init(self, extend=""):
        # 零网络：仅准备请求头
        self.headers = {
            "User-Agent": UA,
            "Accept": ("text/html,application/xhtml+xml,application/xml;"
                       "q=0.9,image/avif,image/webp,*/*;q=0.8"),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": MAIN + "/",
        }
        self._permit = None
        self.host = MAIN
        self.header = self.headers
        self._cookie = ""
        self._cf_lock = threading.Lock()
        return self

    def getName(self):
        return "旺红影视"

    def isVideoFormat(self, url):
        url = url or ""
        return any(e in url for e in (".m3u8", ".mp4", ".ts", ".flv", ".mkv"))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    # ===================== 网络 =====================
    def _req(self, url, headers=None, cookies=None, data=None,
             is_post=False, allow_redirects=True):
        """统一取文本。self.fetch/post 优先（smoke 与真机均可），失败回空串。"""
        hd = dict(getattr(self, "headers", {"User-Agent": UA}))
        if headers:
            hd.update(headers)
        try:
            if is_post:
                r = self.post(url, data=data, headers=hd, cookies=cookies,
                              timeout=20, allow_redirects=allow_redirects)
            else:
                r = self.fetch(url, headers=hd, cookies=cookies,
                               timeout=20, allow_redirects=allow_redirects)
            if not r:
                return ""
            text = r.text or ""
        except Exception as e:
            self._log("req err=" + type(e).__name__ + " " + str(e)[:100])
            text = ""
        if not is_post and MAIN in url and \
                (not text or self._is_cf_challenge(text)):
            self._log("cf stage=challenge len=%d" % len(text or ""))
            with self._cf_lock:
                html = self._cf_bypass(url)
            return html or text
        return text

    def _log(self, stage, err=None):
        try:
            print("[wanghong] %s%s" % (stage, " " + type(err).__name__ if err else ""))
        except Exception:
            pass

    # ---------- Cloudflare 過盾（技能包 cloudflare_webview_bypass） ----------
    def _is_cf_challenge(self, text):
        body = str(text or "").lower()
        if len(body) > 30000 or "li_img" in body:
            return False
        marks = ("cf_chl_opt", "just a moment", "attention required",
                 "ui-uam-box", "ge_ua_p",
                 "checking your browser")
        return any(m in body for m in marks) or \
            ("challenge-platform" in body and "cloudflare" in body)

    def _looks_like_real_page(self, text):
        body = str(text or "")
        if not body or self._is_cf_challenge(body):
            return False
        return "li_img" in body or "/movie/" in body or len(body) > 30000

    def _session_path(self):
        if getattr(self, "_session_file", ""):
            return self._session_file
        import os
        try:
            base_dir = os.path.dirname(os.path.abspath(__file__))
        except Exception:
            base_dir = "/storage/emulated/0/VodPlus/LocalFiles/py_18"
        self._session_file = os.path.join(base_dir, ".wanghong_webview_session.json")
        return self._session_file

    def _ensure_session(self):
        if getattr(self, "_session_loaded", False):
            return
        self._session_loaded = True
        try:
            import os
            if not os.path.isfile(self._session_path()):
                return
            with open(self._session_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._cookie = str(data.get("cookie") or "")
                ua = str(data.get("ua") or "")
                if ua:
                    self.header["User-Agent"] = ua
        except Exception:
            pass

    def _save_session(self):
        try:
            import os
            if not self._cookie:
                return
            tmp = self._session_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"cookie": self._cookie,
                           "ua": self.header.get("User-Agent", "")}, f)
            os.replace(tmp, self._session_path())
        except Exception:
            pass

    @staticmethod
    def _cookie_names(cookie):
        names = []
        for part in str(cookie or "").split(";"):
            name = part.strip().partition("=")[0].strip()
            if name and name not in names:
                names.append(name)
        return names

    def _cookie_forms(self, target_url):
        host = urlsplit(self.host).netloc
        forms = [target_url, self.host + "/", self.host,
                 "https://www." + host + "/", "https://www." + host]
        seen, out = set(), []
        for u in forms:
            if u and u not in seen:
                seen.add(u)
                out.append(u)
        return out

    def _read_cookies(self, manager, target_url):
        try:
            manager.flush()
        except Exception:
            pass
        merged = {}
        for u in self._cookie_forms(target_url):
            try:
                c = str(manager.getCookie(u) or "")
            except Exception:
                c = ""
            for part in c.split(";"):
                part = part.strip()
                name = part.partition("=")[0].strip()
                if name and "=" in part:
                    merged[name] = part
        return "; ".join(merged.values())

    def _cf_activity(self):
        from java import jclass

        def is_activity(obj):
            if obj is None:
                return False
            try:
                from android.app import Activity
                return isinstance(obj, Activity)
            except Exception:
                pass
            try:
                return bool(jclass("android.app.Activity").isInstance(obj))
            except Exception:
                return False

        try:
            from java.lang import Class
            cls = Class.forName("android.app.ActivityThread")
            thread = cls.getMethod("currentActivityThread", None).invoke(None, None)
            field = cls.getDeclaredField("mActivities")
            field.setAccessible(True)
            for record in field.get(thread).values().toArray():
                try:
                    rc = record.getClass()
                    paused = rc.getDeclaredField("paused")
                    paused.setAccessible(True)
                    if paused.getBoolean(record):
                        continue
                    af = rc.getDeclaredField("activity")
                    af.setAccessible(True)
                    act = af.get(record)
                    if is_activity(act):
                        return act, "activity"
                except Exception:
                    continue
        except Exception:
            pass
        try:
            from com.fongmi.android.tv import App
            act = App.get().getActivity()
            if is_activity(act):
                return act, "activity"
        except Exception:
            pass
        try:
            from android.app import ActivityThread
            app = ActivityThread.currentActivityThread().getApplication()
            if app is not None:
                return app, "application"
        except Exception:
            pass
        return None, "none"

    def _webview_get(self, target_url, silent_only=False):
        import threading
        self._cf_last_reason = ""
        try:
            from java import jclass, dynamic_proxy
            from java.lang import Runnable
            from android.webkit import ValueCallback
            from android.os import Handler, Looper
        except Exception as e:
            self._log("cf stage=import err=" + type(e).__name__)
            self._cf_last_reason = "import"
            return ""
        wait = threading.Event()
        state = {"html": "", "dialog": None, "web": None, "done": False,
                 "ticks": 0, "extracting": False, "shown": False,
                 "can_show": False, "reason": ""}
        refs = {}
        self._cf_refs = refs
        try:
            handler = Handler(Looper.getMainLooper())
        except Exception as e:
            self._log("cf stage=handler err=" + type(e).__name__)
            self._cf_last_reason = "handler"
            return ""
        outer = self

        def build():
            try:
                act, kind = outer._cf_activity()
                outer._log("cf stage=context kind=%s" % kind)
                if act is None or (kind == "activity" and act.isFinishing()):
                    state["reason"] = "no_activity"
                    wait.set()
                    return
                WebView = jclass("android.webkit.WebView")
                WebViewClient = jclass("android.webkit.WebViewClient")
                CookieManager = jclass("android.webkit.CookieManager")
                AlertDialog = jclass("android.app.AlertDialog")
                OnClick = jclass("android.content.DialogInterface$OnClickListener")
                ViewGroup = jclass("android.view.ViewGroup")
                manager = CookieManager.getInstance()
                manager.setAcceptCookie(True)
                if outer._cookie:
                    for part in outer._cookie.split(";"):
                        part = part.strip()
                        if "=" in part:
                            manager.setCookie(outer.host, part)
                            manager.setCookie(target_url, part)
                    manager.flush()
                web = WebView(act)
                state["web"] = web
                refs["web"] = web
                manager.setAcceptThirdPartyCookies(web, True)
                settings = web.getSettings()
                settings.setJavaScriptEnabled(True)
                settings.setDomStorageEnabled(True)
                settings.setDatabaseEnabled(True)
                settings.setLoadWithOverviewMode(True)
                settings.setUseWideViewPort(True)
                try:
                    ua = str(settings.getUserAgentString() or "")
                    if ua:
                        outer.header["User-Agent"] = ua
                except Exception:
                    pass
                client = WebViewClient()
                refs["client"] = client
                web.setWebViewClient(client)
                try:
                    density = act.getResources().getDisplayMetrics().density
                except Exception:
                    density = 2.0
                web.setLayoutParams(ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    int(180 * density + 0.5)))

                def finish(success, reason=""):
                    if state["done"]:
                        return
                    state["done"] = True
                    state["reason"] = reason
                    if success:
                        ck = outer._read_cookies(manager, target_url)
                        if ck:
                            outer._cookie = ck
                            outer._save_session()
                        outer._log("cf stage=webview_html ok=True body_len=%d names=%d shown=%s"
                                   % (len(state["html"]), len(outer._cookie_names(ck)), state["shown"]))
                    try:
                        web.stopLoading()
                        web.destroy()
                    except Exception:
                        pass
                    if state["dialog"] is not None:
                        try:
                            state["dialog"].dismiss()
                        except Exception:
                            pass
                    wait.set()

                def show_dialog():
                    if state["done"] or state["shown"] or not state["can_show"]:
                        return
                    try:
                        state["dialog"].show()
                        state["shown"] = True
                        outer._log("cf stage=dialog_shown tick=%d" % state["ticks"])
                    except Exception as e:
                        state["can_show"] = False
                        state["dialog"] = None
                        outer._log("cf stage=dialog_fallback_offscreen err=" + type(e).__name__)

                def extract_html(force=False):
                    if state["done"] or state["extracting"]:
                        return
                    state["extracting"] = True

                    class HtmlCallback(dynamic_proxy(ValueCallback)):
                        def onReceiveValue(self, value):
                            state["extracting"] = False
                            try:
                                raw = str(value or "")
                                html_text = json.loads(raw) if raw else ""
                                if not isinstance(html_text, str):
                                    html_text = str(html_text or "")
                                if outer._looks_like_real_page(html_text):
                                    state["html"] = html_text
                                    finish(True)
                                    return
                                if state["ticks"] >= 6:
                                    show_dialog()
                            except Exception as e:
                                outer._log("cf stage=grab err=" + type(e).__name__)

                    callback = HtmlCallback()
                    refs["callback"] = callback
                    try:
                        web.evaluateJavascript(
                            "(function(){return document.documentElement.outerHTML;})()",
                            callback)
                    except Exception as e:
                        state["extracting"] = False
                        outer._log("cf stage=grab err=" + type(e).__name__)

                class Listener(dynamic_proxy(OnClick)):
                    def __init__(self, positive):
                        super().__init__()
                        self.positive = positive

                    def onClick(self, dialog, which):
                        if self.positive:
                            extract_html(True)
                        else:
                            finish(False, "cancelled")

                class Poll(dynamic_proxy(Runnable)):
                    def run(self):
                        if state["done"]:
                            return
                        state["ticks"] += 1
                        if state["ticks"] >= 2:
                            extract_html(False)
                        if state["done"]:
                            return
                        max_ticks = 18 if silent_only else (130 if state["can_show"] else 36)
                        if state["ticks"] >= max_ticks:
                            finish(False, "timeout" if state["shown"] else "offscreen_no_html")
                            return
                        handler.postDelayed(self, 700)

                poll = Poll()
                refs["poll"] = poll
                if kind == "activity" and not silent_only:
                    try:
                        positive = Listener(True)
                        negative = Listener(False)
                        refs["listener"] = (positive, negative)
                        builder = AlertDialog.Builder(act)
                        builder.setTitle("验证（完成后自动关闭）")
                        builder.setView(web)
                        builder.setPositiveButton("完成", positive)
                        builder.setNegativeButton("取消", negative)
                        dialog = builder.create()
                        dialog.setCanceledOnTouchOutside(False)
                        state["dialog"] = dialog
                        refs["dialog"] = dialog
                        state["can_show"] = True
                    except Exception as e:
                        state["can_show"] = False
                        outer._log("cf stage=dialog_fallback_offscreen err=" + type(e).__name__)
                web.loadUrl(target_url)
                handler.postDelayed(poll, 500)
            except Exception as e:
                outer._log("cf stage=context err=" + type(e).__name__)
                if not state["reason"]:
                    state["reason"] = "offscreen_no_html"
                wait.set()

        class BuildImpl(dynamic_proxy(Runnable)):
            def run(self):
                build()

        refs["build"] = BuildImpl()
        try:
            handler.post(refs["build"])
        except Exception as e:
            self._log("cf stage=post err=" + type(e).__name__)
            self._cf_last_reason = "handler"
            return ""
        if not wait.wait(20 if silent_only else 95):
            self._log("cf stage=poll err=WaitTimeout")
            state["reason"] = state["reason"] or "timeout"
        html_text = state["html"] or ""
        if html_text and self._looks_like_real_page(html_text):
            return html_text
        self._cf_last_reason = state["reason"] or "offscreen_no_html"
        self._log("cf stage=poll err=NoHtml reason=%s" % self._cf_last_reason)
        return ""

    def _cf_bypass(self, target_url, silent_only=False):
        self._log("cf stage=bypass_start")
        html_text = self._webview_get(target_url, silent_only=silent_only)
        if html_text:
            self._log("cf stage=done via=webview")
            return html_text
        self._log("cf stage=dialog_got ok=False reason=%s" % getattr(self, "_cf_last_reason", ""))
        return ""

    # ===================== 解析助手 =====================
    @staticmethod
    def _parse_extend(extend):
        d = {}
        if isinstance(extend, dict):
            return {str(k): str(v) for k, v in extend.items()}
        if isinstance(extend, str):
            s = extend.strip().strip("{}")
            for seg in re.split(r"[,&]", s):
                if "=" in seg:
                    k, v = seg.split("=", 1)
                    d[k.strip()] = v.strip()
        return d

    @staticmethod
    def _clean(s):
        return re.sub(r"<[^>]+>", "", _html.unescape(s or "")).strip()

    def _parse_list(self, h):
        """通用列表卡片 → vod dict 列表。按 li_img 块切分，天然跳过顶部导航。"""
        out, seen = [], set()
        for block in re.split(r'<div class="li_img">', h or "")[1:]:
            mid = re.search(
                r'href="/movdetail/([^."]+)\.html"[^>]*>\s*<img[^>]*\bsrc="([^"]+)"',
                block)
            if not mid:
                continue
            vid, pic = mid.group(1), mid.group(2)
            if not vid or vid in seen:
                continue
            seen.add(vid)
            mr = re.search(r'class="rgba1"[^>]*>([^<]*)<', block)
            remark = self._clean(mr.group(1)) if mr else ""
            mt = re.search(r'class="name"[^>]*>\s*<a[^>]*>([^<]+)</a>', block)
            if not mt:
                mt = re.search(r'class="alink"[^>]*title="([^"]+)"', block)
            title = self._clean(mt.group(1)) if mt else vid
            ma = re.search(r'class="actor"[^>]*>([^<]*)<', block)
            actor = self._clean(ma.group(1)) if ma else ""
            out.append({
                "vod_id": vid,
                "vod_name": title,
                "vod_pic": pic,
                "vod_remarks": remark or actor,
            })
        return out

    # ===================== 首页（零网络）=====================
    def homeContent(self, filter):
        cls = [{"type_id": tid, "type_name": name} for tid, name in MAIN_CATS]

        def _group(sub):
            vals = [{"n": "全部", "v": ""}]
            vals += [{"n": n, "v": t} for t, n in sub]
            return [{"key": "类型", "name": "类型", "value": vals}]

        filters = {
            "A2SQSSe417LaA": _group(SUB_MOVIE),
            "A3t4CRt0cYsop": _group(SUB_SERIES),
        }
        return {"class": cls, "filters": filters}

    def getHomeContent(self, filter=True):
        return self.homeContent(filter)

    def homeVideoContent(self):
        try:
            h = self._req(MAIN + "/")
            return {"list": self._parse_list(h)}
        except Exception:
            return {"list": []}

    # ===================== 分类 =====================
    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(str(pg) or "1")
        except Exception:
            pg = 1
        if pg < 1:
            pg = 1
        tid = str(tid or "").strip()
        ext = self._parse_extend(extend)
        # 选中子分类则改用其独立 movtype id
        sub = ext.get("类型") or ext.get("type") or ""
        real_tid = sub if sub else tid
        if not real_tid:
            return {"list": [], "page": pg, "pagecount": pg,
                    "limit": 24, "total": 0}

        url = "%s/movtype/%s/%d.html" % (MAIN, real_tid, pg)
        h = self._req(url)
        lst = self._parse_list(h)

        # 真实末页：取分页链接里同 tid 的最大页号
        nums = re.findall(
            r'/movtype/%s/(\d+)\.html' % re.escape(real_tid), h or "")
        if nums:
            pagecount = max([int(x) for x in nums] + [pg])
        else:
            pagecount = (pg + 1) if lst else pg
        limit = len(lst) or 24
        total = max(limit * pagecount, limit)
        return {"list": lst, "page": pg, "pagecount": pagecount,
                "limit": limit, "total": total}

    # ===================== 详情 =====================
    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) and ids else ids
        vid = str(vid or "").strip()
        vid = vid.rstrip("/").split("/movdetail/")[-1].split("/")[-1]
        vid = vid.replace(".html", "")
        if not vid:
            return {"list": []}

        h = self._req(MAIN + "/movdetail/" + vid + ".html")

        # 标题
        title = ""
        tm = re.search(r'<span class="name">([^<]+)</span>', h or "")
        if not tm:
            tm = re.search(r'<p class="name[^"]*">([^<]+)</p>', h or "")
        if tm:
            title = self._clean(tm.group(1))
        if not title:
            om = re.search(r'<meta property="og:title" content="([^"]*)"', h or "")
            title = self._clean(om.group(1)) if om else vid

        # 封面（详情主图 class="dpic"，非 "dpic dh" 推荐图）
        pic = ""
        pm = re.search(r'<img[^>]*class="dpic"[^>]*\bsrc="([^"]+)"', h or "")
        if not pm:
            pm = re.search(r'<img[^>]*\bsrc="([^"]+)"[^>]*class="dpic"', h or "")
        if pm:
            pic = pm.group(1)

        # meta: .dlall 内 dt(标签)/dd(值)
        def _meta(label):
            m = re.search(
                r'<dt>\s*%s[：:]*\s*</dt>\s*<dd[^>]*>(.*?)</dd>' % label,
                h or "", re.S)
            return self._clean(m.group(1)) if m else ""

        actor = _meta("主演")
        director = _meta("导演")
        area = _meta("地区")
        year = _meta("年代")
        remark = _meta("备注") or _meta("更新")
        lang = _meta("语言")

        # 简介
        desc = ""
        dm = re.search(r'<div class="des_xy[^"]*">(.*?)</div>', h or "", re.S)
        if dm:
            desc = self._clean(dm.group(1))

        vod = {
            "vod_id": vid,
            "vod_name": title,
            "vod_pic": pic,
            "vod_year": year,
            "vod_area": area,
            "vod_remarks": remark,
            "vod_actor": actor,
            "vod_director": director,
            "vod_lang": lang,
            "vod_content": desc,
        }

        # 多线路：span#line-N 为线路名，dd.line-N 为该线剧集
        line_names = {}
        for m in re.finditer(r'<span id="line-(\d+)"[^>]*>([^<]*)</span>', h or ""):
            line_names[m.group(1)] = self._clean(m.group(2))

        # dd 块起点（dd 可能带 style，故只锚定起始标签）
        starts = [(m.group(1), m.start())
                  for m in re.finditer(r'<dd class="line-(\d+)[^"]*"', h or "")]
        froms, urls, used = [], [], set()
        for i, (idx, pos) in enumerate(starts):
            end = starts[i + 1][1] if i + 1 < len(starts) else len(h)
            seg = h[pos:end]
            eps = re.findall(
                r'href="(/movplay/[^"]+\.html)"[^>]*>\s*([^<]+?)\s*</a>', seg)
            if not eps:
                continue
            name = line_names.get(idx) or ("线路" + str(int(idx) + 1))
            base, k = name, 2
            while name in used:
                name = "%s%d" % (base, k)
                k += 1
            used.add(name)
            froms.append(name)
            parts = []
            for href, label in eps:
                label = self._clean(label).replace("$", "＄")
                parts.append("%s$%s%s" % (label, MAIN, href))
            urls.append("#".join(parts))

        if froms and urls and len(froms) == len(urls):
            vod["vod_play_from"] = "$$$".join(froms)
            vod["vod_play_url"] = "$$$".join(urls)
        else:
            vod["vod_play_from"] = ""
            vod["vod_play_url"] = ""

        return {"list": [vod]}

    # ===================== 搜索 =====================
    def _ensure_permit(self, return_path):
        """过人机验证，拿 maccms_human_permit cookie（3 小时）。

        关键：服务端会校验「GET 挑战 → POST 校验」之间的真实耗时，
        若过快（滑块交互 < ~0.6s）直接回 400。页面 JS 的 minSubmitMs=550，
        故此处 GET 后必须停顿约 1s 再 POST，并上报一致的 duration_ms。
        """
        if getattr(self, "_permit", None):
            return self._permit
        try:
            hc = MAIN + "/human-check?return=" + quote(return_path, safe="")
            r = self.fetch(hc, headers=self.headers, timeout=20)
            page = (r.text if r else "") or ""
            m = re.search(r'name="challenge"[^>]*value="([^"]+)"', page)
            if not m:
                return ""
            # 模拟滑块交互耗时：停顿后以真实毫秒数上报 duration_ms
            t0 = time.time()
            time.sleep(1.0)
            dur = max(600, int((time.time() - t0) * 1000))
            data = {
                "challenge": m.group(1),
                "return": return_path,
                "duration_ms": str(dur),
                "move_points": "37",
                "final_percent": "100",
                "pressed": "true",
                "released": "true",
            }
            vh = {
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": MAIN,
                "Referer": hc,
                "User-Agent": UA,
            }
            vr = self.post(MAIN + "/human-check/verify", data=data,
                           headers=vh, timeout=20, allow_redirects=False)
            permit = ""
            if vr is not None:
                chain = [vr] + list(getattr(vr, "history", []) or [])
                for resp in chain:
                    try:
                        c = resp.cookies.get("maccms_human_permit")
                        if c:
                            permit = c
                            break
                    except Exception:
                        pass
                    try:
                        sc = resp.headers.get("Set-Cookie", "") or ""
                        mm = re.search(r'maccms_human_permit=([^;]+)', sc)
                        if mm:
                            permit = mm.group(1)
                            break
                    except Exception:
                        pass
            self._permit = permit
            return permit
        except Exception:
            return ""

    def _permit_cookie(self):
        p = getattr(self, "_permit", None)
        return {"maccms_human_permit": p} if p else None

    def searchContent(self, key, quick, pg="1"):
        # 站點搜索 403（瀏覽器實測，站點問題），直接回空不觸發過盾
        try:
            pg = int(str(pg) or "1")
        except Exception:
            pg = 1
        return {"list": [], "page": pg, "pagecount": pg,
                "limit": 24, "total": 0}

    # ===================== 播放 =====================
    def _resolve_play(self, movplay_url):
        """movplay 页 → iframe → proxy 接口 → 直链。失败回空串。"""
        try:
            u = movplay_url
            if u.startswith("/"):
                u = MAIN + u
            h = self._req(u)
            if not h:
                return ""
            fm = re.search(r'<iframe[^>]+src="([^"]+)"', h)
            if not fm:
                return ""
            src = _html.unescape(fm.group(1))
            if src.startswith("//"):
                src = "https:" + src
            pr = urlparse(src)
            origin = "%s://%s" % (pr.scheme, pr.netloc)
            qs = parse_qs(pr.query)
            v = (qs.get("v") or qs.get("url") or [""])[0]
            if not v:
                vm = re.search(r'[?&](?:v|url)=([A-Za-z0-9]+)', src)
                v = vm.group(1) if vm else ""
            if not v:
                return ""
            # 取 player.html 内的 proxy 接口基址，拿不到就用 origin/proxy/
            ph = self._req(src, headers={"Referer": MAIN + "/"})
            api = ""
            bm = re.search(r'(https?://[^"\']+/proxy/)', ph or "")
            if bm:
                api = bm.group(1) + v
            else:
                api = origin + "/proxy/" + v
            j = self._req(api, headers={"Accept": "application/json",
                                        "Referer": origin + "/"})
            if j:
                try:
                    d = _json.loads(j)
                    final = (d.get("url") or "").strip()
                    if final:
                        if final.startswith("//"):
                            final = "https:" + final
                        elif final.startswith("/"):
                            final = origin + final
                        return final
                except Exception:
                    pass
            # 旧 playerx/lunli 兜底
            if "playerx" in src.lower():
                return origin + "/lunli/" + v
            return ""
        except Exception:
            return ""

    def playerContent(self, flag, id, vipFlags):
        pid = str(id or "").strip()
        final = self._resolve_play(pid)
        if final:
            # 直链 parse:0；只带 UA（带 Referer 会被源站 403）
            return {"parse": 0, "playUrl": "",
                    "url": final, "header": {"User-Agent": UA}}
        # 兜底：交给解析器
        if pid.startswith("/"):
            pid = MAIN + pid
        return {"parse": 1, "playUrl": "", "url": pid,
                "header": {"User-Agent": UA}}

    # ===================== 相关推荐 =====================
    def recommendContent(self, *args, **kwargs):
        """FongMi 详情页相关推荐：复用详情页内「猜你喜欢」卡片（li_img 同构）。"""
        try:
            ids = args[0] if args else kwargs.get("ids")
            vid = ids[0] if isinstance(ids, (list, tuple)) and ids else ids
            vid = str(vid or "").strip().rstrip("/").split("/movdetail/")[-1]
            vid = vid.split("/")[-1].replace(".html", "")
            if not vid:
                return {"list": []}
            h = self._req(MAIN + "/movdetail/" + vid + ".html")
            lst = [x for x in self._parse_list(h) if x.get("vod_id") != vid]
            return {"list": lst[:18]}
        except Exception:
            return {"list": []}

    # 本地代理：直链无需改写
    def localProxy(self, param):
        return [404, "text/plain", None]
