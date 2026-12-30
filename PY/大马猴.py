# -*- coding: utf-8 -*-
# 大马猴影视(https://dmhyy.com) TVBox 爬虫
# 站点为 Vue SPA，后端 JSON 接口需 SHA-256 签名头；
# 播放地址为 dmh1.* 令牌，需走 /api.php/web/decode/url(POST protobuf) 换取真实 m3u8。
import json
import time
import hashlib
import secrets

from base.spider import Spider

# 主域名；ext.site 可覆盖。模块级缓存线路映射，避免 playerContent 与
# detailContent 分属不同实例时（部分客户端每次调用都新建实例）丢映射。
MAIN_HOST = "https://dmhyy.com"
_SRC_MAP = {}


class Spider(Spider):
    '''
    配置示例：
    {
        "key": "dmhyy",
        "name": "大马猴",
        "type": 3,
        "api": ".所在路径/大马猴.py",
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 1,
        "changeable": 1,
        "ext": {
            "site": "https://skykb.com"
        }
    },
    ext.site 可填备用域名（首页 siteConfig.domain 给出的 https://skykb.com）
    '''

    def init(self, extend=""):
        self.host = MAIN_HOST
        if extend:
            try:
                site = (json.loads(extend).get('site') or '').split(',')[0].strip()
                if site:
                    self.host = site.rstrip('/')
            except Exception:
                pass
        # 站点 web 端内置的客户端凭据
        self.aid = "cde75dbd61ce274e07e8ce29"
        self.finger = "505a0e62069a061e07698eb4b6327d88"
        self.sk = "9b1fccddb6f8e1b385de7e6e736e050144a7f3a208130fff"
        self.ver = "1"
        self.ua = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')
        self.srcMap = {}
        self.print_log = False

    def getName(self):
        return "大马猴"

    def isVideoFormat(self, url):
        url = str(url or '')
        return any(e in url for e in ('.m3u8', '.mp4', '.flv', '.ts', '.mkv'))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def homeContent(self, filter):
        resp = self.getJson("/api.php/web/index/home", {})
        data = resp.get('data') or {}
        result = {}
        classes = []
        filters = {}
        sort_values = [
            {"n": "最近更新", "v": "time"},
            {"n": "最多播放", "v": "hits"},
            {"n": "评分最高", "v": "score"},
        ]
        for c in data.get('categories') or []:
            name = str(c.get('type_name') or '')
            if not name:
                continue
            # 列表接口只认 type_name，因此直接用中文名作为 type_id
            classes.append({'type_id': name, 'type_name': name})
            fo = c.get('filter_options') or {}
            f = []
            if fo.get('class'):
                f.append({"key": "class", "name": "类型",
                          "value": [{"n": "全部", "v": ""}] + [{"n": i, "v": i} for i in fo['class']]})
            if fo.get('area'):
                f.append({"key": "area", "name": "地区",
                          "value": [{"n": "全部", "v": ""}] + [{"n": i, "v": i} for i in fo['area']]})
            if fo.get('year'):
                f.append({"key": "year", "name": "年份",
                          "value": [{"n": "全部", "v": ""}] + [{"n": str(i), "v": str(i)} for i in fo['year']]})
            f.append({"key": "sort", "name": "排序", "value": sort_values})
            filters[name] = f
        result['class'] = classes
        if filter:
            result['filters'] = filters
        return result

    def homeVideoContent(self):
        resp = self.getJson("/api.php/web/index/home", {})
        data = resp.get('data') or {}
        vods = self.getvod(data.get('recommend') or [])
        if not vods:
            for c in data.get('categories') or []:
                vods.extend(self.getvod(c.get('videos') or []))
        return {'list': vods}

    def categoryContent(self, tid, pg, filter, extend):
        extend = extend or {}
        params = {
            'type_name': tid,
            'page': pg,
            'sort': extend.get('sort') or 'hits',
        }
        for k in ('class', 'area', 'year'):
            v = extend.get(k)
            if v:
                params[k] = v
        resp = self.getJson("/api.php/web/filter/vod", params)
        lst = resp.get('data') or []
        return {
            'list': self.getvod(lst),
            'page': int(pg),
            'pagecount': 9999,
            'limit': 90,
            'total': 999999,
        }

    def detailContent(self, ids):
        vod_id = str(ids[0])
        data = {}
        lst = []
        # 站点偶发返回空数据/空播放组，重试几次
        for attempt in range(3):
            resp = self.getJson("/api.php/web/vod/get_detail", {'vod_id': vod_id})
            data = resp if isinstance(resp, dict) else {}
            lst = data.get('data') or []
            if lst and str(lst[0].get('vod_play_url') or ''):
                break
            if attempt < 2:
                time.sleep(0.8)
        if not lst:
            return {'list': []}
        raw = lst[0]
        # 数据在、但播放组为空：可能是备用域名返回了残缺数据，换主域名再取一次
        if not str(raw.get('vod_play_url') or '') and self.host != MAIN_HOST:
            self.log("播放组为空，回落主域名重取详情")
            self.host = MAIN_HOST
            resp = self.getJson("/api.php/web/vod/get_detail", {'vod_id': vod_id})
            lst = (resp or {}).get('data') or []
            if lst:
                data, raw = resp, lst[0]
        vods = self.getvod([raw])
        vod = vods[0]

        shows = {}
        for p in data.get('vodplayer') or []:
            code = str(p.get('from') or '')
            if code:
                shows[code] = p.get('show') or code
        # 线路映射放模块级：部分客户端 detailContent / playerContent 不同实例
        self.srcMap = _SRC_MAP
        self.srcMap.clear()
        froms = [x for x in str(raw.get('vod_play_from') or '').split('$$$') if x]
        groups = str(raw.get('vod_play_url') or '').split('$$$')
        play_from = []
        play_url = []
        for idx, code in enumerate(froms):
            if idx >= len(groups):
                break
            eps = []
            for item in groups[idx].split('#'):
                item = item.strip()
                if not item:
                    continue
                if '$' in item:
                    name, url = item.split('$', 1)
                else:
                    name, url = '%s' % (len(eps) + 1), item
                if not url:
                    continue
                eps.append(f"{name}${url}")
            if not eps:
                continue
            # 显示名用站点给的 show，flag 仍是线路代码，播放时再映射回来
            label = str(shows.get(code) or code)
            base = label
            i = 2
            while label in self.srcMap:
                label = f"{base}{i}"
                i += 1
            self.srcMap[label] = code
            play_from.append(label)
            play_url.append('#'.join(eps))
        vod['vod_play_from'] = '$$$'.join(play_from)
        vod['vod_play_url'] = '$$$'.join(play_url)
        return {'list': [vod]}

    def searchContent(self, key, quick, pg="1"):
        lst = []
        # 站点偶发返回空结果（code 仍为 200），重试几次
        for attempt in range(3):
            data = self.getJson("/api.php/web/search/index", {'wd': key, 'page': pg, 'limit': 15})
            lst = data.get('data') if isinstance(data, dict) else data
            if lst:
                break
            if attempt < 2:
                time.sleep(0.8)
        return {'list': self.getvod(lst or []), 'page': pg, 'pagecount': 999}

    def playerContent(self, flag, id, vipFlags):
        url = str(id or '')
        # flag 是详情页给的显示名，映射回站点线路代码；实例重建导致映射丢失时
        # 直接用 flag 兜底（站端只校验 from 非空，不校验具体值）。
        key = str(flag or '')
        vod_from = self.srcMap.get(key) or key or 'lzm3u8'
        if url.startswith('dmh1.'):
            url = self.decodeUrl(url, vod_from)
        header = {
            'User-Agent': self.ua,
            'Referer': f'{self.host}/',
        }
        return {'parse': 0, 'url': url, 'header': header}

    def localProxy(self, param):
        pass

    # ---------- 内部方法 ----------

    def getJson(self, path, params):
        data = self._getJsonOnce(self.host, path, params)
        # ext 指向的备用域名失效时（返回非 JSON），自动回落主域名重试一次
        if not data and self.host != MAIN_HOST:
            self.log(f"备用域名无响应，回落主域名 {path}")
            self.host = MAIN_HOST
            data = self._getJsonOnce(self.host, path, params)
        return data

    def _getJsonOnce(self, host, path, params):
        try:
            rsp = self.fetch(f"{host}{path}", params=params, headers=self.getheaders(), timeout=15)
            data = rsp.json()
        except Exception as e:
            self.log(f"请求失败 {path}: {e}")
            return {}
        if isinstance(data, dict) and data.get('code') != 200:
            self.log(f"接口异常 {path}: {data.get('code')} {data.get('msg')}")
        return data if isinstance(data, dict) else {}

    def getheaders(self, proto=False):
        t, n, sign = self.sign()
        headers = {
            'User-Agent': self.ua,
            'x-platform': 'web',
            'X-Client': 'YOUR_PUBLIC_CLIENT_ID',
            'Referer': f'{self.host}/',
            'x-aid': self.aid,
            'x-ave': self.ver,
            'x-time': t,
            'x-nonc': n,
            'x-sign': sign,
        }
        if proto:
            headers['Content-Type'] = 'application/x-protobuf'
            headers['Accept'] = 'application/x-protobuf'
        else:
            headers['Accept'] = 'application/json'
        return headers

    def sign(self):
        t = str(int(time.time() * 1000))
        nonce = secrets.token_hex(16)
        raw = (f"finger={self.finger}&id={self.aid}&nonce={nonce}"
               f"&sk={self.sk}&time={t}&v={self.ver}")
        sig = hashlib.sha256(raw.encode('utf-8')).hexdigest().upper()
        return t, nonce, sig

    def decodeUrl(self, token, vod_from):
        """dmh1.* 令牌 -> 真实播放地址（失败重试一次，签名按新时间重算）"""
        last_msg = ''
        for attempt in range(2):
            t, nonce, sig = self.sign()
            body = (self.pbStr(1, token) + self.pbStr(2, vod_from or '') + self.pbNum(3, t)
                    + self.pbStr(4, nonce) + self.pbStr(5, sig) + self.pbStr(6, self.aid)
                    + self.pbNum(7, self.ver))
            try:
                rsp = self.post(f"{self.host}/api.php/web/decode/url", data=body,
                                headers=self.getheaders(proto=True), timeout=15)
                fields = self.pbParse(rsp.content)
            except Exception as e:
                self.log(f"解码失败 {token[:24]}: {e}")
                continue
            if fields.get(1) == 1 and fields.get(3):
                return str(fields.get(3))
            last_msg = f"code={fields.get(1)} msg={fields.get(2)}"
            time.sleep(0.3)
        self.log(f"解码返回异常: {last_msg}")
        return ''

    def pbVarint(self, value):
        out = bytearray()
        value = int(value)
        while value >= 0x80:
            out.append((value & 0x7f) | 0x80)
            value >>= 7
        out.append(value)
        return bytes(out)

    def pbStr(self, field, value):
        b = str(value).encode('utf-8')
        return self.pbVarint(field << 3 | 2) + self.pbVarint(len(b)) + b

    def pbNum(self, field, value):
        return self.pbVarint(field << 3) + self.pbVarint(int(value))

    def pbParse(self, buf):
        """极简 protobuf 解析，返回 {field: value}（1=code 2=msg 3=url）"""
        res = {}
        i = 0
        n = len(buf)
        while i < n:
            tag = 0
            shift = 0
            while i < n:
                c = buf[i]
                i += 1
                tag |= (c & 0x7f) << shift
                shift += 7
                if not c & 0x80:
                    break
            field = tag >> 3
            wt = tag & 7
            if wt == 0:
                val = 0
                shift = 0
                while i < n:
                    c = buf[i]
                    i += 1
                    val |= (c & 0x7f) << shift
                    shift += 7
                    if not c & 0x80:
                        break
                res[field] = val
            elif wt == 2:
                ln = 0
                shift = 0
                while i < n:
                    c = buf[i]
                    i += 1
                    ln |= (c & 0x7f) << shift
                    shift += 7
                    if not c & 0x80:
                        break
                data = buf[i:i + ln]
                i += ln
                try:
                    res[field] = data.decode('utf-8')
                except Exception:
                    res[field] = data
            else:
                break
        return res

    def getvod(self, array):
        vods = []
        for i in array or []:
            if not isinstance(i, dict):
                continue
            area = i.get('vod_area')
            if isinstance(area, list):
                area = ','.join([str(x) for x in area])
            cls = i.get('vod_class')
            if isinstance(cls, list):
                cls = ','.join([str(x) for x in cls])
            score = i.get('vod_douban_score')
            try:
                score = f"{float(score):.1f}" if score else ''
            except Exception:
                score = ''
            vods.append({
                'vod_id': str(i.get('vod_id') or ''),
                'vod_name': i.get('vod_name') or '',
                'vod_pic': i.get('vod_pic') or i.get('vod_pic_slide') or '',
                'vod_remarks': i.get('vod_remarks') or '',
                'vod_year': str(i.get('vod_year') or ''),
                'vod_area': area or '',
                'vod_lang': i.get('vod_lang') or '',
                'vod_actor': i.get('vod_actor') or '',
                'vod_director': i.get('vod_director') or '',
                'vod_content': i.get('vod_content') or i.get('vod_blurb') or '',
                'vod_score': score,
                'vod_class': cls or '',
            })
        return vods
