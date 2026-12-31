# -*- coding: utf-8 -*-
"""
韩剧TV (http://aikangoo.org/hanju) TVBox 爬虫

站点形态: 苹果CMS v10 + 定制 vfed 模板，纯 HTML/JSON，无 Cloudflare，无 JS 渲染依赖。

  首页            /hanju/
  分类            /hanju/index.php/vod/{tid}.html        （HTML 只有第 1 页有效）
  分类真实分页     /hanju/index.php/ajax/data?mid=1&tid={tid}&page={n}&limit=20
                  → {"code":1,"page":n,"pagecount":N,"total":M,"list":[...]}
                  这是全站唯一可用的分页口子，本爬虫分类走它（每页 20 条、有正确总数）。
  详情            /hanju/index.php/detail-id-{vid}.html
  播放            /hanju/index.php/play-id-{vid}-{sid}-{nid}.html
                  页内 <iframe id="fed-play-iframe" data-play="..." data-pars="...">
                  直链还原: base64(data-play[3:])  → m3u8（实测 200 可播）
  搜索            /hanju/index.php/vod/search.html?wd=关键词   （GET/POST 均可用）

已知站点限制:
  - 只能用 http://aikangoo.org/hanju ；裸根 /hanju 之外返回 403、https 报 SSL 错误。
  - 站点挂在 GOEDGE WAF 之后：普通 requests 的 TLS 指纹会被直接 502，必须用
    curl_cffi 的浏览器指纹；首页/详情报文里会出现「Verify Yourself」验证页，
    该验证只是把隐藏字段 POST 回原 URL，本爬虫已自动完成（_solve_waf）。
  - WAF 后若源站不可用，会返回 502「Failed to read origin site」，属站点侧问题，
    这时各接口都会空，等源站恢复即可。
  - 采集接口 /api.php/provide/vod/ 一律返回 closed（已关闭）。
  - 分类 HTML 的 -p2.html 起返回的是全站「最新更新」聚合页，与 tid 无关，故分类不走 HTML 翻页。
  - 详情页的线路 tab 与集数块顺序一致，按 sid 分组即可还原多线路。

字段来源: h1.fed-part-eone / 列表卡片 data-original 封面 / fed-list-remarks 备注 /
          li>span.fed-text-muted 后的 主演·导演·分类·地区·年份·更新 /
          div.fed-part-esan 简介 / fed-drop-item 内的 play-id 集数链接。
"""
import base64
import json
import re
import time
from urllib.parse import quote, unquote, urljoin

# 站点在 GOEDGE WAF 之后：普通 requests 的 TLS 指纹会被直接 502，
# 必须用 curl_cffi 的浏览器指纹；环境里没有就退回 requests（可能 502）。
try:
    from curl_cffi import requests as _http
    _HAS_CFFI = True
except Exception:
    import requests as _http
    _HAS_CFFI = False

from base.spider import Spider

DEFAULT_CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "6", "type_name": "动作片"},
    {"type_id": "7", "type_name": "喜剧片"},
    {"type_id": "8", "type_name": "爱情片"},
    {"type_id": "9", "type_name": "科幻片"},
    {"type_id": "10", "type_name": "恐怖片"},
    {"type_id": "11", "type_name": "剧情片"},
    {"type_id": "12", "type_name": "战争片"},
    {"type_id": "20", "type_name": "纪录片"},
    {"type_id": "13", "type_name": "国产剧"},
    {"type_id": "14", "type_name": "港台剧"},
    {"type_id": "15", "type_name": "日韩剧"},
    {"type_id": "16", "type_name": "欧美剧"},
    {"type_id": "21", "type_name": "泰国剧"},
    {"type_id": "30", "type_name": "短剧"},
    {"type_id": "22", "type_name": "大陆综艺"},
    {"type_id": "23", "type_name": "日韩综艺"},
    {"type_id": "24", "type_name": "港台综艺"},
    {"type_id": "25", "type_name": "欧美综艺"},
    {"type_id": "26", "type_name": "国产动漫"},
    {"type_id": "27", "type_name": "日本动漫"},
    {"type_id": "28", "type_name": "欧美动漫"},
    {"type_id": "29", "type_name": "港台动漫"},
]


class Spider(Spider):
    siteKey = "aikangoo"

    def init(self, extend=""):
        self.host = "http://aikangoo.org/hanju"
        self.name = "韩剧TV"
        self.ua = ("Mozilla/5.0 (Linux; Android 14; 22127RK46C) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
        self.timeout = 20
        self.limit = 20
        self._classes = None
        self._s = None
        if not _HAS_CFFI:
            self.log("警告：未安装 curl_cffi，站点 WAF 会直接 502，建议 pip install curl_cffi")

    # ---------- 基础 ----------
    def getName(self):
        return self.name

    def getDependence(self):
        return []

    def isVideoFormat(self, url):
        url = url or ""
        return any(x in url for x in (".m3u8", ".mp4", ".flv", ".ts"))

    def manualVideoCheck(self):
        return False

    def _headers(self, referer=None):
        return {"User-Agent": self.ua, "Referer": referer or (self.host + "/")}

    def _session(self):
        if self._s is None:
            if _HAS_CFFI:
                self._s = _http.Session(impersonate="chrome124")
            else:
                self._s = _http.Session()
            self._s.headers.update(self._headers())
        return self._s

    @staticmethod
    def _is_waf(txt):
        return bool(txt) and len(txt) < 6000 and "GOEDGE_WAF_CAPTCHA_ID" in txt

    @staticmethod
    def _bad(txt):
        if not txt:
            return True
        if "502 Bad Gateway" in txt[:400] or "503 Service" in txt[:400]:
            return True
        if len(txt) < 600 and "window.location" in txt:
            return True
        return False

    def _solve_waf(self, url, referer=None):
        """GOEDGE WAF 的「I'm not a robot」只是把隐藏字段 POST 回同一 URL，纯 HTTP 可解。"""
        sess = self._session()
        try:
            rsp = sess.get(url, headers=self._headers(referer), timeout=self.timeout)
            txt = rsp.text or ""
        except Exception as e:
            self.log(f"WAF GET 失败: {type(e).__name__}")
            return False
        if not self._is_waf(txt):
            return not self._bad(txt) and len(txt) > 600
        cid = re.search(r'name="GOEDGE_WAF_CAPTCHA_ID"\s+value="([^"]+)"', txt)
        nonce = re.search(r'setAttribute\("value","(\d+)"\)', txt)
        if not cid:
            return False
        data = {"nonce": nonce.group(1) if nonce else "",
                "GOEDGE_WAF_CAPTCHA_ID": cid.group(1)}
        post_h = {**self._headers(url), "Origin": "http://aikangoo.org",
                  "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                  "Content-Type": "application/x-www-form-urlencoded"}
        for _ in range(2):
            try:
                sess.post(url, data=data, headers=post_h, timeout=self.timeout)
            except Exception as e:
                self.log(f"WAF POST 失败: {type(e).__name__}")
                return False
            time.sleep(0.8)
            try:
                chk = sess.get(url, headers=self._headers(referer), timeout=self.timeout)
            except Exception:
                return False
            if not self._is_waf(chk.text) and not self._bad(chk.text):
                self.log("GOEDGE WAF 验证通过")
                return True
            # 再取一次验证页拿新的 nonce 重试
            txt = chk.text
            if not self._is_waf(txt):
                return False
            cid2 = re.search(r'name="GOEDGE_WAF_CAPTCHA_ID"\s+value="([^"]+)"', txt)
            nonce2 = re.search(r'setAttribute\("value","(\d+)"\)', txt)
            if not cid2:
                return False
            data = {"nonce": nonce2.group(1) if nonce2 else "",
                    "GOEDGE_WAF_CAPTCHA_ID": cid2.group(1)}
        self.log("GOEDGE WAF 验证未通过")
        return False

    def _get(self, url, referer=None, tries=3):
        """带上 WAF 验证与 502 退避；必要时先过一遍验证再重试。"""
        sess = self._session()
        last = ""
        for i in range(tries):
            try:
                rsp = sess.get(url, headers=self._headers(referer),
                               timeout=self.timeout, allow_redirects=True)
                txt = rsp.text or ""
                last = txt
                if self._is_waf(txt):
                    self.log("命中 GOEDGE WAF 验证页，尝试自动通过")
                    self._solve_waf(url, referer)
                    continue
                if rsp.status_code == 200 and not self._bad(txt):
                    return txt
            except Exception as e:
                self.log(f"GET 失败 {url}: {type(e).__name__}")
            time.sleep(1.5 * (i + 1))
        return "" if self._bad(last) or self._is_waf(last) else last

    def _get_json(self, url, referer=None):
        txt = self._get(url, referer)
        if not txt:
            return None
        txt = txt.strip()
        if not txt.startswith("{"):
            return None
        try:
            return json.loads(txt)
        except Exception:
            return None

    @staticmethod
    def _un(s):
        if not s:
            return ""
        return (s.replace("&amp;", "&").replace("&quot;", '"')
                 .replace("&#39;", "'").replace("&lt;", "<")
                 .replace("&gt;", ">").replace("&nbsp;", " ").strip())

    @staticmethod
    def _clean(t):
        t = re.sub(r"<br\s*/?>", "\n", t or "")
        t = re.sub(r"<[^>]+>", "", t)
        return re.sub(r"[ \t\r\f\v]+", " ", t).strip()

    def _pic(self, p):
        p = (p or "").strip()
        if not p:
            return ""
        if p.startswith("//"):
            return "http:" + p
        if p.startswith("http"):
            return p
        return urljoin(self.host + "/", p)

    def _abs(self, u):
        """站内相对链接一律补 /hanju 前缀（站点根域 / 会 403）。"""
        u = (u or "").strip()
        if not u:
            return ""
        if u.startswith("http"):
            return u
        if u.startswith("//"):
            return "http:" + u
        u = re.sub(r"^/*hanju/*", "", u)
        return self.host + "/" + u.lstrip("/")

    # ---------- 苹果CMS ajax 列表 ----------
    def _ajax(self, tid="", page=1):
        url = (f"{self.host}/index.php/ajax/data?mid=1&page={page}&limit={self.limit}")
        if tid:
            url += f"&tid={tid}"
        return self._get_json(url)

    def _item2vod(self, it):
        return {
            "vod_id": str(it.get("vod_id") or ""),
            "vod_name": self._un(it.get("vod_name") or ""),
            "vod_pic": self._pic(it.get("vod_pic") or ""),
            "vod_remarks": self._un(it.get("vod_remarks") or ""),
            "vod_year": str(it.get("vod_year") or ""),
            "vod_area": self._un(it.get("vod_area") or ""),
        }

    # ---------- 列表解析（HTML 兜底 / 搜索） ----------
    def _parse_cards(self, html):
        out, seen = [], set()
        if not html:
            return out
        pat = (r'href="(?:/hanju)?/index\.php/detail-id-(\d+)\.html"\s+data-original="([^"]*)"'
               r'[\s\S]{0,600}?<a[^>]*class="fed-list-title[^"]*"[^>]*>\s*([^<]+?)\s*</a>')
        for m in re.finditer(pat, html):
            vid, pic, name = m.group(1), m.group(2), self._un(m.group(3))
            if not vid or vid in seen or not name:
                continue
            seen.add(vid)
            seg = m.group(0)
            rm = re.search(r'fed-list-remarks[^>]*>\s*([^<]*?)\s*<', seg)
            item = {
                "vod_id": vid,
                "vod_name": name,
                "vod_pic": self._pic(pic),
                "vod_remarks": self._un(rm.group(1)) if rm else "",
            }
            out.append(item)
        if out:
            return out
        # 兜底：只有 id 和标题
        for m in re.finditer(r'href="(?:/hanju)?/index\.php/detail-id-(\d+)\.html"[^>]*>([^<]{1,60})</a>', html):
            vid, name = m.group(1), self._un(m.group(2))
            if vid in seen or not name or name.startswith("第"):
                continue
            seen.add(vid)
            out.append({"vod_id": vid, "vod_name": name, "vod_pic": "", "vod_remarks": ""})
        return out

    # ---------- 首页 ----------
    def _build_classes(self):
        classes, seen = [], set()
        html = self._get(self.host + "/")
        for m in re.finditer(r'href="/hanju/index\.php/vod/(\d+)\.html"[^>]*>([^<]{1,10})</a>', html or ""):
            tid, name = m.group(1), self._un(m.group(2))
            if not name or name in ("更多", "全部") or tid in seen:
                continue
            seen.add(tid)
            classes.append({"type_id": tid, "type_name": name})
        return classes if len(classes) >= 4 else [dict(c) for c in DEFAULT_CLASSES]

    def homeContent(self, filter=False):
        if not self._classes:
            self._classes = self._build_classes()
        return {"class": self._classes, "filters": {}}

    def homeVideoContent(self):
        j = self._ajax("", 1)
        lst = [self._item2vod(it) for it in (j or {}).get("list") or []]
        if lst:
            return {"list": lst}
        return {"list": self._parse_cards(self._get(self.host + "/"))}

    # ---------- 分类 ----------
    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = max(1, int(str(pg or "1").strip()))
        except Exception:
            page = 1
        tid = str(tid or "1").strip()
        m = re.search(r"vod/(\d+)\.html", tid)
        if m:
            tid = m.group(1)
        tid = re.sub(r"\D", "", tid) or "1"

        j = self._ajax(tid, page)
        if j and isinstance(j.get("list"), list):
            lst = [self._item2vod(it) for it in j.get("list")]
            try:
                pc = int(j.get("pagecount") or 0) or max(1, page)
            except Exception:
                pc = max(1, page)
            try:
                total = int(j.get("total") or 0) or self.limit * pc
            except Exception:
                total = self.limit * pc
            return {"list": lst, "page": page, "pagecount": pc,
                    "limit": self.limit, "total": total}

        # 兜底：HTML 分类页（只有第 1 页有效，站点的 -pN.html 是全站最新聚合页）
        if page == 1:
            lst = self._parse_cards(self._get(f"{self.host}/index.php/vod/{tid}.html"))
            return {"list": lst, "page": 1, "pagecount": 1,
                    "limit": len(lst) or 24, "total": len(lst)}
        return {"list": [], "page": page, "pagecount": 1, "limit": 0, "total": 0}

    # ---------- 详情 ----------
    def _li_field(self, html, label):
        mm = re.search(r'<span class="fed-text-muted">\s*' + label + r'\s*[：:]\s*</span>'
                       r'([\s\S]{0,8000}?)</li>', html)
        if not mm:
            return ""
        seg = mm.group(1)
        links = [self._un(x).strip() for x in re.findall(r'>([^<>]+)</a>', seg)]
        links = [x for x in links if x and "javascript" not in x]
        return ", ".join(links) if links else self._un(self._clean(seg))

    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        vid = str(vid or "").strip()
        m = re.search(r"detail-id-(\d+)\.html", vid) or re.search(r"(\d+)", vid)
        if not m:
            return {"list": []}
        vid = m.group(1)
        html = self._get(f"{self.host}/index.php/detail-id-{vid}.html")
        if not html:
            return {"list": []}

        name = ""
        hm = re.search(r'<h1[^>]*class="[^"]*fed-part-eone[^"]*"[^>]*>([\s\S]{0,300}?)</h1>', html)
        if hm:
            name = self._un(self._clean(hm.group(1)))
        if not name:
            tm = re.search(r"<title>([^<]*)</title>", html)
            if tm:
                name = re.sub(r"[-_|].*$", "", self._un(tm.group(1))).strip()

        pic = ""
        pm = re.search(r'data-original="([^"]+)"', html)
        if pm:
            pic = self._pic(pm.group(1))

        remark = ""
        rm = re.search(r'<span class="fed-list-remarks[^"]*"[^>]*>\s*([^<]*?)\s*</span>', html)
        if rm:
            remark = self._un(rm.group(1))

        desc = ""
        dm = re.search(r'<div class="fed-part-esan">([\s\S]{0,4000}?)</div>', html)
        if dm:
            desc = self._clean(dm.group(1))
        if not desc:
            dm = re.search(r'<meta name="description" content="([^"]*)"', html)
            if dm:
                desc = self._un(dm.group(1))

        # 线路名：集数块（fed-play-item）之前的 tab 区
        head = html.split("fed-play-item")[0]
        labels, order = {}, []
        for lm in re.finditer(r'href="(?:/hanju)?/index\.php/play-id-\d+-(\d+)-1\.html"[^>]*>\s*([^<]+?)\s*</a>', head):
            sid, lname = lm.group(1), self._un(lm.group(2))
            if not lname or lname.startswith("立即播放") or re.match(r"^第?\d+集", lname):
                continue
            if sid not in labels:
                labels[sid] = lname
                order.append(sid)

        body = html.split("fed-play-item", 1)[1] if "fed-play-item" in html else html
        groups = {}
        for em in re.finditer(r'href="(?:/hanju)?(/index\.php/play-id-\d+-(\d+)-(\d+)\.html)"[^>]*>\s*([^<]+?)\s*</a>', body):
            purl, sid, nid, epname = em.group(1), em.group(2), em.group(3), self._un(em.group(4))
            if not purl or not sid:
                continue
            eps = groups.setdefault(sid, [])
            if any(u == self._abs(purl) for n, u in eps):
                continue
            eps.append((epname or f"第{nid}集", self._abs(purl)))

        from_list, url_list = [], []
        for sid in order + [s for s in groups if s not in order]:
            eps = groups.get(sid) or []
            if not eps:
                continue
            eps = sorted(eps, key=lambda x: int(re.search(r"-(\d+)\.html$", x[1]).group(1))
                         if re.search(r"-(\d+)\.html$", x[1]) else 0)
            from_list.append(labels.get(sid) or f"线路{sid}")
            url_list.append("#".join(f"{n}${u}" for n, u in eps))

        vod = {
            "vod_id": vid,
            "vod_name": name or "未知",
            "vod_pic": pic,
            "vod_remarks": remark,
            "vod_year": self._li_field(html, "年份"),
            "vod_area": self._li_field(html, "地区"),
            "vod_actor": self._li_field(html, "主演"),
            "vod_director": self._li_field(html, "导演"),
            "vod_class": self._li_field(html, "分类") or self._li_field(html, "类型"),
            "vod_lang": self._li_field(html, "语言"),
            "vod_content": desc,
            "vod_play_from": "$$$".join(from_list),
            "vod_play_url": "$$$".join(url_list),
        }
        return {"list": [vod]}

    # ---------- 搜索 ----------
    def searchContent(self, key, quick, pg="1"):
        try:
            page = max(1, int(str(pg or "1").strip()))
        except Exception:
            page = 1
        kw = str(key or "").strip()
        if not kw:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0}
        url = f"{self.host}/index.php/vod/search.html"
        html = self._get(url + "?wd=" + quote(kw))
        if not html:
            html = self._get(url + "?wd=" + quote(kw) + f"&page={page}")
        lst = self._parse_cards(html)
        if page > 1:
            lst = []
        return {"list": lst, "page": page, "pagecount": 1,
                "limit": len(lst) or 24, "total": len(lst)}

    # ---------- 播放 ----------
    @staticmethod
    def _dec_play(raw):
        raw = (raw or "").strip()
        if not raw:
            return ""
        for cut in (3, 0, 2, 4):
            try:
                s = base64.b64decode(raw[cut:] + "=" * (-len(raw[cut:]) % 4))
                s = s.decode("utf-8", "ignore").strip()
            except Exception:
                continue
            if s.startswith("http"):
                return s
        return ""

    def playerContent(self, flag, id, vipFlags):
        pid = str(id or "").strip()
        if not pid:
            return {"parse": 0, "url": "", "header": self._headers()}
        if self.isVideoFormat(pid):
            return {"parse": 0, "url": pid, "header": self._headers()}

        url = self._abs(pid)
        html = self._get(url, referer=self.host + "/")
        if not html:
            return {"parse": 1, "url": url, "header": self._headers()}

        # 1) vfed 模板：iframe data-play（base64 三位偏移）
        dp = re.search(r'data-play="([^"]+)"', html)
        if dp:
            real = self._dec_play(dp.group(1))
            if real:
                return {"parse": 0, "url": real,
                        "header": {"User-Agent": self.ua, "Referer": url}}

        # 2) 兼容苹果CMS player_aaaa
        pm = re.search(r'player_aaaa\s*=\s*(\{[\s\S]{0,3000}?\})\s*<', html)
        if pm:
            try:
                data = json.loads(pm.group(1))
                real = data.get("url") or ""
                enc = str(data.get("encrypt") or "0")
                if enc == "1":
                    real = base64.b64decode(real).decode("utf-8", "ignore")
                elif enc == "2":
                    real = base64.b64decode(unquote(real)).decode("utf-8", "ignore")
                    real = unquote(real)
                if str(real).startswith("http"):
                    return {"parse": 0, "url": real,
                            "header": {"User-Agent": self.ua, "Referer": url}}
            except Exception:
                pass

        # 3) 兜底：m3u8 明文
        mm = re.search(r'https?://[^\s"\'<>\\]+?\.m3u8[^\s"\'<>\\]*', html)
        if mm:
            return {"parse": 0, "url": mm.group(0),
                    "header": {"User-Agent": self.ua, "Referer": url}}

        return {"parse": 1, "url": url, "header": self._headers()}

    def localProxy(self, param):
        pass
