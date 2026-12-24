# coding: utf-8
# 站点：新劇集影院  https://www.xjujitv.com/
# 类型：目录式自建 CMS（IIS/ASP），GB2312 编码；播放数据在 /playdata/<a>/<vid>.js，直链 m3u8（parse:0）
import re
import sys
from urllib.parse import quote, urljoin

sys.path.append('..')
try:
    from base.spider import Spider as BaseSpider
except Exception:
    from spider import Spider as BaseSpider


class Spider(BaseSpider):

    # ====== 站点信息（换站只改这里）======
    SITE_NAME = "新劇集影院"
    HOST = "https://www.xjujitv.com"

    def __init__(self):
        self.host = self.HOST
        self.headers = {
            "User-Agent": ("Mozilla/5.0 (Linux; Android 14; 22127RK46C/Pixel5) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/120.0.0.0 Mobile Safari/537.36"),
            "Referer": self.HOST + "/",
        }
        # 静态分类（二级目录，具标准翻页 /xx/yy/indexN.html）
        self.classes = [
            {"type_id": "fuli/lunlipian",        "type_name": "经典禁片"},
            {"type_id": "dianshi/oumeiju",       "type_name": "欧美剧"},
            {"type_id": "dianshi/cctvju",        "type_name": "内地剧"},
            {"type_id": "dianshi/tvbju",         "type_name": "香港剧"},
            {"type_id": "dianshi/hanguoju",      "type_name": "韩国剧"},
            {"type_id": "dianshi/taiwanju",      "type_name": "台湾剧"},
            {"type_id": "dianshi/ribenju",       "type_name": "日本剧"},
            {"type_id": "dianshi/taiguoju",      "type_name": "泰国剧"},
            {"type_id": "dianshi/haiwaiju",      "type_name": "海外剧"},
            {"type_id": "dianying/juqingpian",   "type_name": "剧情片"},
            {"type_id": "dianying/dongzuopian",  "type_name": "动作片"},
            {"type_id": "dianying/xijupian",     "type_name": "喜剧片"},
            {"type_id": "dianying/aiqingpian",   "type_name": "爱情片"},
            {"type_id": "dianying/zhanzhengpian", "type_name": "战争片"},
            {"type_id": "dianying/kehuanpian",   "type_name": "科幻片"},
            {"type_id": "dianying/kongbupian",   "type_name": "恐怖片"},
            {"type_id": "dianying/jilupian",     "type_name": "纪录片"},
            {"type_id": "duanju/xiandaidushi",   "type_name": "现代都市"},
            {"type_id": "duanju/guzhuangxianxia", "type_name": "古装仙侠"},
            {"type_id": "duanju/niandaichuanyue", "type_name": "年代穿越"},
            {"type_id": "duanju/nvpinlianai",    "type_name": "女频恋爱"},
            {"type_id": "duanju/naodongxuanyi",  "type_name": "脑洞悬疑"},
            {"type_id": "duanju/fanzhuannixi",   "type_name": "反转逆袭"},
            {"type_id": "dongman/donghuapian",   "type_name": "动画电影"},
            {"type_id": "dongman/dongmanjuchang", "type_name": "动漫剧场"},
            {"type_id": "zongyiyule/zongyijiemu", "type_name": "综艺节目"},
            {"type_id": "zongyiyule/nba",        "type_name": "篮球赛事"},
            {"type_id": "zongyiyule/zuqiu",      "type_name": "足球赛事"},
        ]
        self.filters = {}

    # ====== 基础接口 ======
    def getName(self):
        return self.SITE_NAME

    def getDependence(self):
        return []

    def init(self, extend=""):
        # 零网络
        return

    def isVideoFormat(self, url):
        u = (url or "").lower()
        return (".m3u8" in u) or u.endswith(".mp4")

    def manualVideoCheck(self):
        return False

    def destroy(self):
        return

    # ====== 工具方法 ======
    def _html(self, url, data=None):
        """统一取 GB2312 页面文本；data 非空走 POST。"""
        try:
            if data is not None:
                r = self.post(url, data=data, headers=self._post_headers())
            else:
                r = self.fetch(url, headers=self.headers)
            if not r:
                return ""
            raw = getattr(r, "content", None)
            if raw:
                return raw.decode("gb2312", errors="ignore")
            return getattr(r, "text", "") or ""
        except Exception as e:
            self.log("fetch fail %s: %s" % (url, e))
            return ""

    def _post_headers(self):
        h = dict(self.headers)
        h["Content-Type"] = "application/x-www-form-urlencoded"
        return h

    def _abs(self, u):
        if not u:
            return ""
        if u.startswith("http"):
            return u
        return urljoin(self.host + "/", u.lstrip("/") if not u.startswith("/") else u)

    _CARD_RE = re.compile(
        r'<li[^>]*class="[^"]*m\d[^"]*"[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*title="([^"]*)"[^>]*>'
        r'\s*<img[^>]*data-original="([^"]*)"[^>]*>(.*?)</a>',
        re.S)
    _AREA_RE = re.compile(r'<div class="index-area[^"]*">(.*?)</ul>', re.S)

    def _parse_cards(self, html):
        """只取主列表区（index-area），避免侧栏重复。"""
        blocks = self._AREA_RE.findall(html)
        if not blocks:
            blocks = [html]
        vods = []
        seen = set()
        for blk in blocks:
            for href, name, pic, rest in self._CARD_RE.findall(blk):
                vid = href.strip()
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                remark = re.sub(r"<[^>]+>", "", rest).strip()
                vods.append({
                    "vod_id": vid,
                    "vod_name": name.strip(),
                    "vod_pic": self._abs(pic.strip()),
                    "vod_remarks": remark,
                })
        return vods

    # ====== 首页 ======
    def homeContent(self, filter):
        return {"class": self.classes, "filters": self.filters if filter else {}}

    def getHomeContent(self, filter):
        return self.homeContent(filter)

    def homeVideoContent(self):
        html = self._html(self.host + "/")
        return {"list": self._parse_cards(html)}

    def getHomeVideoContent(self):
        return self.homeVideoContent()

    # ====== 分类 ======
    def categoryContent(self, tid, pg, filter, extend):
        tid = str(tid or "").strip().strip("/")
        try:
            page = int(pg or 1)
        except Exception:
            page = 1
        if page <= 1:
            url = "%s/%s/" % (self.host, tid)
        else:
            url = "%s/%s/index%d.html" % (self.host, tid, page)
        html = self._html(url)
        vods = self._parse_cards(html)
        nums = re.findall(r'index(\d+)\.html', html)
        pagecount = max([int(x) for x in nums]) if nums else page
        if pagecount < page:
            pagecount = page
        return {
            "list": vods,
            "page": page,
            "pagecount": pagecount,
            "limit": len(vods) or 60,
            "total": pagecount * (len(vods) or 60),
        }

    def getCategoryContent(self, tid, pg, filter, extend):
        return self.categoryContent(tid, pg, filter, extend)

    # ====== 详情 ======
    @staticmethod
    def _norm_ids(ids):
        if ids is None:
            return ""
        if isinstance(ids, (list, tuple)):
            if not ids:
                return ""
            ids = ids[0]
        if isinstance(ids, bytes):
            ids = ids.decode("utf-8", errors="ignore")
        return str(ids).strip()

    def _skeleton(self, vid, title="", pic="", remark="解析中"):
        return {"list": [{
            "vod_id": vid,
            "vod_name": title or self.SITE_NAME,
            "vod_pic": pic or "",
            "vod_remarks": remark,
            "vod_content": "",
            "vod_play_from": "云播",
            "vod_play_url": "正片$" + str(vid),
        }]}

    def detailContent(self, ids):
        vid = self._norm_ids(ids)
        if not vid:
            return {"list": []}
        url = self._abs(vid)
        html = self._html(url)
        if not html:
            return self._skeleton(vid)

        name = self._first(r'<dt class="name"><h1>([^<]+)</h1>', html)
        pic = self._first(r'<div class="ct-l"><img src="([^"]+)"', html)
        remark = self._first(r'<span class="bz">([^<]*)</span>', html)
        director = self._clean(self._first(r'导演：</span>(.*?)</dd>', html))
        actor = self._clean(self._first(r'主演：</span>(.*?)</dt>', html))
        area = self._clean(self._first(r'地区：</span>(.*?)</dd>', html))
        year = self._clean(self._first(r'年份：</span>(.*?)</dd>', html))
        vtype = self._clean(self._first(r'类型：</span>(.*?)</dt>', html))
        content = self._clean(self._first(r'剧情介绍：</span>\s*<p>(.*?)</p>', html))

        froms, urls = self._parse_play(html)
        if not froms:
            return self._skeleton(vid, name, self._abs(pic), remark or "暂无播放源")

        vod = {
            "vod_id": vid,
            "vod_name": name or self.SITE_NAME,
            "vod_pic": self._abs(pic),
            "vod_year": year,
            "vod_area": area,
            "vod_remarks": remark,
            "vod_actor": actor,
            "vod_director": director,
            "vod_content": content or ("%s %s" % (vtype, remark)).strip(),
            "vod_play_from": "$$$".join(froms),
            "vod_play_url": "$$$".join(urls),
        }
        return {"list": [vod]}

    def getDetailContent(self, ids):
        return self.detailContent(ids)

    def _parse_play(self, html):
        """解析多线路播放列表。
        线路名在 <li id="tab8N" ...>线路名</li>；
        剧集在 <div id="stab8N"> ... <li><a href='播放页' ...>集名</li></a>"""
        route_names = re.findall(
            r'<li[^>]*id="tab8(\d+)"[^>]*>(?:</i>)?([^<]+)</li>', html)
        name_map = {}
        for idx, nm in route_names:
            name_map[idx] = re.sub(r"<[^>]+>", "", nm).strip() or ("云播线路" + idx)

        froms, urls = [], []
        # 每个 stab8N 块
        for m in re.finditer(r'<div id="stab8(\d+)"[^>]*class="[^"]*playlist[^"]*"[^>]*>(.*?)(?=<div id="stab8\d+"|<div id="stab2"|$)', html, re.S):
            idx, block = m.group(1), m.group(2)
            eps = re.findall(r"<a[^>]*href=['\"]([^'\"]+)['\"][^>]*>([^<]+)", block)
            parts = []
            for href, ep in eps:
                ep = ep.strip()
                href = href.strip()
                if not href or not ep:
                    continue
                # 集名禁含裸 $；播放ID为播放页路径
                ep = ep.replace("$", " ")
                parts.append("%s$%s" % (ep, href))
            if not parts:
                continue
            froms.append(name_map.get(idx, "云播线路" + idx))
            urls.append("#".join(parts))

        # 兜底：若上面没匹配到，直接抓 videourl 区
        if not froms:
            eps = re.findall(r"<a[^>]*title=['\"][^'\"]*['\"][^>]*href=['\"]([^'\"]+-\d+-\d+\.html)['\"][^>]*>([^<]+)", html)
            parts = []
            for href, ep in eps:
                ep = ep.strip().replace("$", " ")
                parts.append("%s$%s" % (ep, href.strip()))
            if parts:
                froms.append("云播")
                urls.append("#".join(parts))
        return froms, urls

    # ====== 搜索 ======
    def searchContent(self, key, quick, pg="1"):
        try:
            body = "searchword=" + quote(str(key).encode("gb2312"))
        except Exception:
            body = "searchword=" + quote(str(key))
        html = self._html(self.host + "/search.asp", data=body)
        return {"list": self._parse_cards(html), "page": 1}

    def getSearchContent(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ====== 播放 ======
    def playerContent(self, flag, id, vipFlags):
        play_url = self._abs(id)
        real = ""
        try:
            html = self._html(play_url)
            # 1) 页面内直接出现 m3u8/mp4
            real = self._first(r'(https?://[^\s"\'<>]+?\.m3u8[^\s"\'<>]*)', html)
            if not real:
                real = self._first(r'(https?://[^\s"\'<>]+?\.mp4[^\s"\'<>]*)', html)
            # 2) 走 playdata js
            if not real:
                js_src = self._first(r'src="(/playdata/[^"]+\.js[^"]*)"', html)
                if js_src:
                    js = self._html(self._abs(js_src))
                    real = self._first(r'\$(https?://[^$\'"\\]+?\.m3u8[^$\'"\\]*)', js)
                    if not real:
                        real = self._first(r'\$(https?://[^$\'"\\]+?\.mp4[^$\'"\\]*)', js)
        except Exception as e:
            self.log("player parse fail: %s" % e)

        if real:
            return {
                "parse": 0,
                "url": real,
                "header": {
                    "User-Agent": self.headers["User-Agent"],
                    "Referer": self.host + "/",
                },
            }
        # 降级：交给盒子嗅探播放页
        return {
            "parse": 1,
            "url": play_url,
            "header": {
                "User-Agent": self.headers["User-Agent"],
                "Referer": self.host + "/",
            },
        }

    def getPlayerContent(self, flag, id, vipFlags):
        return self.playerContent(flag, id, vipFlags)

    def localProxy(self, param):
        return [200, "text/plain", b""]

    # ====== 小工具 ======
    @staticmethod
    def _first(pattern, text, default=""):
        m = re.search(pattern, text or "", re.S)
        return m.group(1).strip() if m else default

    @staticmethod
    def _clean(s):
        if not s:
            return ""
        s = re.sub(r"<[^>]+>", "", s)
        s = re.sub(r"&nbsp;", " ", s)
        return re.sub(r"\s+", " ", s).strip()
