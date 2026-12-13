"""
vendor_assets.py -- ดาวน์โหลด Chart.js และฟอนต์ (Kanit, IBM Plex Mono) มาเก็บใน static/ เพื่อให้หน้าเว็บทำงานออฟไลน์ได้

วิธีรัน (ครั้งเดียว ต้องต่ออินเทอร์เน็ต; รันจากโฟลเดอร์หลักของโปรเจกต์):
    python vendor_assets.py

ผลลัพธ์:
    static/vendor/chart.umd.min.js     (Chart.js 4.4.1)
    static/fonts/fonts.css + ไฟล์ .woff2
หลังรันเสร็จ รีสตาร์ท python app.py -- แอปจะตรวจพบไฟล์เหล่านี้และใช้ไฟล์ในเครื่องแทน CDN อัตโนมัติ
(ถ้าไม่มีไฟล์ แอปยังใช้ CDN เหมือนเดิม จึงไม่ต้องรันสคริปต์นี้ก็ได้ ถ้าไม่ต้องการใช้ออฟไลน์)
"""
import hashlib
import os
import re
import sys

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE_DIR, "static")
CHART_URL = "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"
FONTS_CSS_URL = ("https://fonts.googleapis.com/css2?family=Kanit:wght@300;400;500;600;700"
                 "&family=IBM+Plex+Mono:wght@400;500&display=swap")
# Google Fonts ส่งไฟล์ woff2 ให้เฉพาะเบราว์เซอร์รุ่นใหม่ จึงต้องแจ้ง User-Agent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def fetch(url, **kw):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=30, **kw)
    r.raise_for_status()
    return r


def vendor_chart():
    data = fetch(CHART_URL).content
    if len(data) < 100_000 or b"Chart" not in data[:2000] + data[-2000:]:
        raise RuntimeError("ไฟล์ Chart.js ที่ได้ดูไม่ถูกต้อง (ขนาดเล็กเกินไปหรือเนื้อหาไม่ตรง)")
    out = os.path.join(STATIC, "vendor")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "chart.umd.min.js"), "wb") as f:
        f.write(data)
    print(f"✅ Chart.js -> static/vendor/chart.umd.min.js ({len(data) / 1024:,.0f} KB)")


def rewrite_fonts_css(css, download):
    """แทนที่ url(https://...) ในไฟล์ CSS ของ Google Fonts ด้วยชื่อไฟล์ในเครื่อง
    download(url) -> (ชื่อไฟล์ที่บันทึกแล้ว) ; คืน (css ใหม่, จำนวนไฟล์ฟอนต์)"""
    urls = re.findall(r"url\((https://[^)]+)\)", css)
    if not urls:
        raise RuntimeError("ไม่พบ url() ของไฟล์ฟอนต์ใน CSS ที่ได้รับ")
    mapping = {}
    for u in urls:
        if u not in mapping:
            mapping[u] = download(u)
    for u, name in mapping.items():
        css = css.replace(f"url({u})", f"url({name})")
    return css, len(mapping)


def vendor_fonts():
    css = fetch(FONTS_CSS_URL).text
    out = os.path.join(STATIC, "fonts")
    os.makedirs(out, exist_ok=True)

    def download(url):
        ext = os.path.splitext(url.split("?")[0])[1] or ".woff2"
        name = hashlib.sha1(url.encode()).hexdigest()[:16] + ext
        with open(os.path.join(out, name), "wb") as f:
            f.write(fetch(url).content)
        return name

    css, n = rewrite_fonts_css(css, download)
    with open(os.path.join(out, "fonts.css"), "w", encoding="utf-8") as f:
        f.write(css)
    print(f"✅ ฟอนต์ -> static/fonts/fonts.css + {n} ไฟล์")


if __name__ == "__main__":
    try:
        vendor_chart()
        vendor_fonts()
    except Exception as e:
        print(f"❌ ไม่สำเร็จ: {type(e).__name__}: {e}")
        print("   ตรวจสอบการเชื่อมต่ออินเทอร์เน็ต แล้วรันใหม่ (แอปยังใช้ CDN ได้ตามปกติ)")
        sys.exit(1)
    print("\nเสร็จแล้ว — รีสตาร์ท python app.py เพื่อใช้ไฟล์ในเครื่อง")
