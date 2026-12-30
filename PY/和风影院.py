# -*- coding: utf-8 -*-
"""
和风影院 (http://www.hfkci.com) TVBox 爬虫

站点形态: 苹果CMS 定制模板，纯 HTML 可解析，无需 JS 渲染，无 Cloudflare。
  首页            /                       导航里 /g/{slug}.html 就是全部分类
  分类第 1 页      /g/{slug}.html
  分类第 n 页      /g/{slug}-{n}.html      页脚给出最大页码
  详情            /news/{vid}.html        注意是 news 路径，不是 vod
  播放页          /mini/{vid}/{sid}/{nid}.html
                 页内 player_aaaa JSON：encrypt=0 直接给 m3u8，
                 encrypt=1/2 是 base64（+urlencode）混淆，本爬虫都会解。

已知站点限制:
  - 采集接口 /api.php/provide/vod/ 返回 closed（已关闭）。
  - 站内搜索 /search/... 返回「搜索功能关闭中」，故 searchContent 返回空，
    不影响首页/分类/详情/播放，客户端搜索时该站点不出结果属预期。

字段来源: h1(+small 备注) / img.media-object(data-original) /
          主演·导演·类型·地区·年份 在 li>span.text-gray 后 /
          #vod-content 简介 / ff-playurl-tab-N 分线路。
"""
import base64
import json
import re
from urllib.parse import unquote

import requests

from base.spider import Spider


class Spider(Spider):
    siteKey = "hefeng"

    def init(self, extend=""):
        self.host = "http://www.hfkci.com"
        self.name = "和风影院"
        self.ua = ("Mozilla/5.0 (Linux; Android 14; 22127RK46C) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
        self.timeout = 20
        self._classes = None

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

    def _get(self, url, referer=None, tries=2):
        for i in range(tries):
            try:
                rsp = requests.get(url, headers=self._headers(referer),
                                   timeout=self.timeout, allow_redirects=True)
                if rsp.status_code == 200 and rsp.text:
                    return rsp.text
            except Exception as e:
                self.log(f"GET 失败 {url}: {type(e).__name__}")
        return ""

    @staticmethod
    def _un(s):
        if not s:
            return ""
        return (s.replace("&amp;", "&").replace("&quot;", '"')
                 .replace("&#39;", "'").replace("&lt;", "<")
                 .replace("&gt;", ">").replace("&nbsp;", " ").strip())

    @staticmethod
    def _clean(html_text):
        t = re.sub(r"<br\s*/?>", "\n", html_text or "")
        t = re.sub(r"<[^>]+>", "", t)
        return re.sub(r"\s+", " ", t).strip()

    def _pic(self, p):
        p = (p or "").strip()
        if not p:
            return ""
        if p.startswith("//"):
            return "http:" + p
        if p.startswith("http"):
            return p
        return self.host + (p if p.startswith("/") else "/" + p)

    # ---------- 列表解析 ----------
    def _parse_list(self, html):
        out, seen = [], set()
        if not html:
            return out
        pat = (r'<a href="/news/(\d+)\.html"><img[^>]*?data-original="([^"]*)"[^>]*?'
               r'alt="([^"]*)"[^>]*>([\s\S]{0,160}?)</a>')
        for m in re.finditer(pat, html):
            vid, pic, name, inner = m.group(1), m.group(2), m.group(3), m.group(4)
            if vid in seen or not name.strip():
                continue
            seen.add(vid)
            remark = ""
            rm = re.search(r'<span class="continu"[^>]*>([^<]*)</span>', inner)
            if rm:
                remark = self._un(rm.group(1))
            out.append({
                "vod_id": vid,
                "vod_name": self._un(name),
                "vod_pic": self._pic(pic),
                "vod_remarks": remark,
            })
        if out:
            return out
        # 兜底：只取 id + 标题
        for m in re.finditer(r'href="/news/(\d+)\.html"[^>]*title="([^"]+)"', html):
            vid, name = m.group(1), self._un(m.group(2))
            if vid in seen or not name:
                continue
            seen.add(vid)
            out.append({"vod_id": vid, "vod_name": name, "vod_pic": "", "vod_remarks": ""})
        return out

    def _pagecount(self, html, slug, pg):
        nums = [int(x) for x in re.findall(r'/g/' + re.escape(slug) + r'-(\d+)\.html', html or "")]
        return max(nums) if nums else max(1, int(pg))

    # ---------- 首页 ----------
    def _build_classes(self):
        classes, seen = [], set()
        html = self._get(self.host + "/")
        for m in re.finditer(r'<a[^>]*href="/g/([A-Za-z0-9_]+)\.html"[^>]*>([^<]{1,12})</a>', html or ""):
            slug, name = m.group(1), self._un(m.group(2))
            if not name or name in ("更多", "热播榜") or slug in seen:
                continue
            seen.add(slug)
            classes.append({"type_id": slug, "type_name": name})
        if not classes:
            classes = [
                {"type_id": "jingdainpian", "type_name": "经典片"},
                {"type_id": "Movie", "type_name": "电影"},
                {"type_id": "TV", "type_name": "电视剧"},
                {"type_id": "ZY", "type_name": "综艺"},
                {"type_id": "ACG", "type_name": "动漫"},
                {"type_id": "DJ", "type_name": "短剧"},
            ]
        return classes

    def homeContent(self, filter=False):
        if not self._classes:
            self._classes = self._build_classes()
        return {"class": self._classes, "filters": {}}

    def homeVideoContent(self):
        # 首页就是各分类的精选混排，直接抓首页卡片
        return {"list": self._parse_list(self._get(self.host + "/"))}

    # ---------- 分类 ----------
    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = max(1, int(str(pg or "1").strip()))
        except Exception:
            page = 1
        slug = str(tid or "Movie").strip().strip("/")
        if slug.endswith(".html"):
            slug = slug[:-5]
        slug = slug.replace("/g/", "")
        url = (f"{self.host}/g/{slug}.html" if page == 1
               else f"{self.host}/g/{slug}-{page}.html")
        html = self._get(url)
        lst = self._parse_list(html)
        pc = self._pagecount(html, slug, page)
        return {"list": lst, "page": page, "pagecount": pc,
                "limit": len(lst) or 24, "total": 24 * pc}

    # ---------- 详情 ----------
    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        vid = str(vid or "").strip()
        m = re.search(r"/news/(\d+)\.html", vid)
        if m:
            vid = m.group(1)
        if not vid:
            return {"list": []}
        html = self._get(f"{self.host}/news/{vid}.html")
        if not html:
            return {"list": []}

        def li_field(label):
            mm = re.search(r'<span class="text-gray">\s*' + label + r'\s*[：:]\s*</span>'
                           r'([\s\S]{0,3000}?)</li>', html)
            if not mm:
                return ""
            seg = mm.group(1)
            links = [self._un(x) for x in re.findall(r'>([^<>]+)</a>', seg)]
            links = [x for x in links if x]
            return ", ".join(links) if links else self._un(self._clean(seg))

        name, remark = "", ""
        hm = re.search(r'<h1[^>]*>([\s\S]{0,200}?)</h1>', html)
        if hm:
            raw = hm.group(1)
            sm = re.search(r'<small[^>]*>([^<]*)</small>', raw)
            if sm:
                remark = self._un(sm.group(1))
            name = self._un(self._clean(re.sub(r'<small[^>]*>[\s\S]*?</small>', "", raw)))
        if not name:
            tm = re.search(r'<title>([^<]*)</title>', html)
            if tm:
                name = re.sub(r"[-_|].*$", "", self._un(tm.group(1))).strip()

        pic = ""
        pm = re.search(r'<img[^>]*class="[^"]*media-object[^"]*"[^>]*data-original="([^"]+)"', html)
        if not pm:
            pm = re.search(r'<img[^>]*data-original="([^"]+)"[^>]*class="[^"]*ff-img', html)
        if pm:
            pic = self._pic(pm.group(1))

        desc = ""
        dm = re.search(r'id="vod-content">([\s\S]{0,6000}?)(?:<div class="[^"]*page-header|</div>\s*</div>)', html)
        if dm:
            desc = self._clean(dm.group(1))
        if not desc:
            dm = re.search(r'关键词：\s*([^<]{10,300})', html)

        # 线路与集数：tab 名 + 各 tab 内 /mini/ 链接
        labels = {}
        for lm in re.finditer(r'data-target="\.ff-playurl-tab-(\d+)"[^>]*>([^<]+)</a>', html):
            labels[lm.group(1)] = self._un(lm.group(2)) or f"线路{lm.group(1)}"

        panes = {}
        for pm2 in re.finditer(r'ff-playurl-tab-(\d+)"[^>]*?data-active="[^"]*"[^>]*>([\s\S]*?)</ul>', html):
            panes[pm2.group(1)] = pm2.group(2)

        from_list, url_list = [], []
        for num in sorted(panes.keys(), key=lambda x: int(x)):
            eps, seen = [], set()
            for em in re.finditer(r'href="(/mini/[^"]+\.html)"[^>]*>([^<]*)</a>', panes[num]):
                purl, epname = em.group(1), self._un(em.group(2))
                if purl in seen:
                    continue
                seen.add(purl)
                eps.append(f"{epname or ('第%d集' % (len(eps) + 1))}${purl}")
            if not eps:
                continue
            from_list.append(labels.get(num) or f"线路{num}")
            url_list.append("#".join(eps))

        vod = {
            "vod_id": vid,
            "vod_name": name or "未知",
            "vod_pic": pic,
            "vod_remarks": remark,
            "vod_year": li_field("年份"),
            "vod_area": li_field("地区"),
            "vod_actor": li_field("主演"),
            "vod_director": li_field("导演"),
            "vod_class": li_field("类型"),
            "vod_content": desc,
            "vod_play_from": "$$$".join(from_list),
            "vod_play_url": "$$$".join(url_list),
        }
        return {"list": [vod]}

    # ---------- 搜索 ----------
    def searchContent(self, key, quick, pg="1"):
        # 站点已关闭站内搜索（/search 返回「搜索功能关闭中」），
        # 采集 API 也已 closed，这里只能如实返回空结果。
        return {"list": [], "page": 1, "pagecount": 1, "limit": 0, "total": 0}

    # ---------- 播放 ----------
    @staticmethod
    def _decrypt(url, encrypt):
        """苹果CMS player_aaaa 的 url 混淆还原。"""
        u = url or ""
        try:
            enc = int(encrypt or 0)
        except Exception:
            enc = 0
        if enc == 0:
            return u
        try:
            if enc == 1:
                return base64.b64decode(u).decode("utf-8", "ignore")
            if enc == 2:
                s1 = unquote(u)
                s2 = base64.b64decode(s1).decode("utf-8", "ignore")
                return unquote(s2)
        except Exception:
            return u
        return u

    def playerContent(self, flag, id, vipFlags):
        pid = str(id or "").strip()
        if not pid:
            return {"parse": 0, "url": "", "header": self._headers()}
        if self.isVideoFormat(pid):
            return {"parse": 0, "url": pid, "header": self._headers()}
        url = pid if pid.startswith("http") else self.host + pid
        html = self._get(url)
        if not html:
            return {"parse": 1, "url": url, "header": self._headers()}
        m = re.search(r'player_aaaa\s*=\s*(\{[\s\S]{0,2000}?\})\s*<?', html)
        if not m:
            return {"parse": 1, "url": url, "header": self._headers()}
        try:
            data = json.loads(m.group(1))
        except Exception:
            return {"parse": 1, "url": url, "header": self._headers()}
        real = self._decrypt(data.get("url") or "", data.get("encrypt"))
        if real.startswith("http"):
            return {"parse": 0, "url": real,
                    "header": {"User-Agent": self.ua, "Referer": url}}
        return {"parse": 1, "url": url, "header": self._headers()}

    def localProxy(self, param):
        pass
