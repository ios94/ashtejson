"""
ashte_sync.py - یارییەکان لە ماڵپەڕی ashtemobile.tututweak.com دەهێنێت و دەیانخاتە ناو سۆرسەکە
بە هەمان شێوازی admin_adder.py (ریلیز + ashtemobile94.json).

بەکارهێنان:
  python ashte_sync.py prepare          -> دەبینێتەوە + ashte_queue.json دروست دەکات
  python ashte_sync.py batch <ژمارە>    -> ٨ یاری لە queue وەردەگرێت و admin_adder.py ی لەسەر دەکات
"""
import base64
import json
import os
import re
import runpy
import subprocess
import sys
import urllib.parse
import zipfile

import requests

SITE_URL = os.environ.get("SITE_URL", "https://udhdhdh.xyz").strip()
SITE_COOKIE = os.environ.get("SITE_COOKIE", "").strip()      # ئارەزوومەندانە: لە GitHub Secrets
SITE_AUTH = os.environ.get("SITE_AUTH_HEADER", "").strip()   # ئارەزوومەندانە: وەک "Bearer xxxx"
DATA_URL = os.environ.get("DATA_URL", "").strip()
SITE_USER = os.environ.get("SITE_USER", "").strip()          # لە GitHub Secrets
SITE_PASS = os.environ.get("SITE_PASS", "")                  # لە GitHub Secrets
SESSION = requests.Session()  # کووکیی لۆگین لێرە دەمێنێتەوە
LIMIT = int(os.environ.get("LIMIT", "0") or 0)  # 0 = هەموو یارییەکان
BATCH_SIZE = 8  # هاوتای MAX_APPS لە admin_adder.py (زیاتر لەمە پشتگوێ دەخرێت)

JSON_FILE = base64.b64decode("YXNodGVtb2JpbGU5NC5qc29u").decode()
QUEUE_FILE = "ashte_queue.json"
FAILED_FILE = "ashte_failed.txt"  # ئەو یارییانەی IPA ـیان دانەبەزی، جارێکی تر هەوڵیان بۆ نادرێت

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
if SITE_COOKIE:
    HEADERS["Cookie"] = SITE_COOKIE
if SITE_AUTH:
    HEADERS["Authorization"] = SITE_AUTH

NAME_KEYS = ("name", "title", "app_name", "appName")
IPA_KEYS = ("downloadURL", "download_url", "install_url", "ipa", "ipa_url", "ipaUrl",
            "ipaURL", "url", "link", "download", "file")
DESC_KEYS = ("localizedDescription", "description", "desc", "features", "mods", "mod")
LIST_KEYS = ("apps", "games", "data", "items", "results", "list")


# ----------------------------------------------------------------- دۆزینەوەی فیدەکە
LOGIN_MSG = ("❌ ماڵپەڕەکە داوای چوونەژوورەوە دەکات. SITE_COOKIE یان SITE_AUTH_HEADER "
             "لە GitHub Secrets دابنێ (یان نوێی بکەرەوە ئەگەر بەسەرچووە).")


def site_get(url, timeout=20, stream=False):
    """کووکی و تۆکن تەنها بۆ ماڵپەڕەکەی خۆت (و DATA_URL) دەنێرێت"""
    trusted = {urllib.parse.urlsplit(u).netloc for u in (SITE_URL, DATA_URL) if u}
    headers = dict(HEADERS)
    if urllib.parse.urlsplit(url).netloc not in trusted:
        headers.pop("Cookie", None)
        headers.pop("Authorization", None)
    return SESSION.get(url, headers=headers, timeout=timeout, stream=stream)


def login():
    """وەک فۆرمی ماڵپەڕەکە: POST /login بە username و password"""
    if not (SITE_USER and SITE_PASS):
        return
    url = urllib.parse.urljoin(SITE_URL, "/login")
    r = SESSION.post(url, data={"username": SITE_USER, "password": SITE_PASS},
                     headers={**HEADERS, "Referer": url}, timeout=30)
    if not r.ok or urllib.parse.urlsplit(r.url).path.startswith("/login"):
        sys.exit(f"❌ لۆگین سەرکەوتوو نەبوو (HTTP {r.status_code}). SITE_USER و SITE_PASS بپشکنە.")
    print("✅ لۆگین سەرکەوتوو بوو")


def check_dl(url):
    """پێش دابەزاندن دڵنیا دەبێتەوە کە لینکی /dl/ دوای لۆگین فایل دەدات"""
    try:
        with site_get(url, timeout=30, stream=True) as r:
            if needs_login(r):
                sys.exit(LOGIN_MSG)
            if not r.ok or "text/html" in r.headers.get("Content-Type", ""):
                print(f"⚠️ لینکی دابەزاندنی یەکەم فایل نادات (HTTP {r.status_code})")
    except requests.RequestException as e:
        print(f"⚠️ نەتوانرا لینکی دابەزاندن بپشکنرێت: {type(e).__name__}")


def needs_login(r):
    return r.status_code in (401, 403) or urllib.parse.urlsplit(r.url).path.startswith("/login")

def candidates_from_site(site_url):
    """لە index.html و فایلە JS ـەکانی ئەو لینکانە دەدۆزێتەوە کە داتاکەی لێ دەهێنرێت"""
    found = []
    r = site_get(site_url)
    if needs_login(r):
        sys.exit(LOGIN_MSG)
    html = r.text
    blobs = [html]
    for src in re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', html, re.I):
        try:
            blobs.append(site_get(urllib.parse.urljoin(site_url, src)).text)
        except Exception:
            pass
    for blob in blobs:
        for m in re.findall(r'fetch\(\s*[\'"`]([^\'"`]+)[\'"`]', blob):
            found.append(m)
        for m in re.findall(r'[\'"`]([^\'"`\s]+\.json(?:\?[^\'"`\s]*)?)[\'"`]', blob):
            found.append(m)
    found = [urllib.parse.urljoin(site_url, u) for u in found if "${" not in u]
    # فایلە باوەکان وەک پاشەکشە
    for guess in ("apps.json", "games.json", "data.json", "ashtemobile.json", "source.json", "list.json",
                  "api/games", "api/apps", "api/list", "api/files", "api/items"):
        found.append(urllib.parse.urljoin(site_url, guess))
    seen, out = set(), []
    for u in found:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def find_item_list(node):
    """گەورەترین لیستی dict ـەکان لە ناو JSON دەدۆزێتەوە"""
    if isinstance(node, list):
        if node and all(isinstance(x, dict) for x in node):
            return node
        return None
    if isinstance(node, dict):
        for k in LIST_KEYS:
            if isinstance(node.get(k), list) and node[k] and isinstance(node[k][0], dict):
                return node[k]
        best = None
        for v in node.values():
            r = find_item_list(v)
            if r and (best is None or len(r) > len(best)):
                best = r
        return best
    return None


def load_feed():
    urls = [DATA_URL] if DATA_URL else candidates_from_site(SITE_URL)
    for u in urls:
        try:
            r = site_get(u, timeout=60)
            if DATA_URL and needs_login(r):
                sys.exit(LOGIN_MSG)
            if r.status_code != 200:
                continue
            items = find_item_list(r.json())
            if items and any(k in items[0] for k in NAME_KEYS):
                print(f"✅ Feed found: {u}  ({len(items)} items)")
                return items
        except Exception:
            continue
    print("❌ Could not find the games feed. Pass the JSON link in the 'data_url' input.")
    sys.exit(1)


# ----------------------------------------------------------------- ڕێکخستنی یارییەکان
def pick(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def abs_url(v):
    v = v.strip()
    if v.startswith("/"):
        v = urllib.parse.urljoin(SITE_URL, v)
    return v


def is_dl(v):
    v = v.lower()
    return v.startswith("http") and (".ipa" in v or "/dl/" in v)


def pick_ipa(d):
    """لینکی دابەزاندن: https://udhdhdh.xyz/dl/<uuid>  یان  /dl/<uuid>  یان تەنها <uuid>"""
    for k in IPA_KEYS:
        v = d.get(k)
        if isinstance(v, str) and is_dl(abs_url(v)):
            return abs_url(v)
    vs = d.get("versions")
    if isinstance(vs, list) and vs and isinstance(vs[0], dict):
        v = pick(vs[0], ("downloadURL", "download_url", "url"))
        if v.lower().startswith("http"):
            return v
    for k in ("uuid", "id", "dl", "dl_id", "file_id", "token"):  # تەنها ناسنامە
        v = d.get(k)
        if isinstance(v, str) and UUID_RE.match(v.strip()):
            return urllib.parse.urljoin(SITE_URL, f"/dl/{v.strip()}")
    for k in IPA_KEYS:  # دوا هەوڵ: هەر لینکێک
        v = d.get(k)
        if isinstance(v, str) and abs_url(v).lower().startswith("http"):
            return abs_url(v)
    return ""


def normalize(items):
    games = []
    for it in items:
        name, ipa = pick(it, NAME_KEYS), pick_ipa(it)
        if name and ipa:
            games.append({"name": name, "ipa": ipa, "desc": pick(it, DESC_KEYS)})
    return games


def existing_names():
    try:
        with open(JSON_FILE, encoding="utf-8") as f:
            return {a.get("name", "").lower().strip() for a in json.load(f).get("apps", [])}
    except Exception:
        return set()


def failed_names():
    try:
        with open(FAILED_FILE, encoding="utf-8") as f:
            return {l.strip().lower() for l in f if l.strip()}
    except Exception:
        return set()


def prepare():
    login()
    games = normalize(load_feed())
    skip = existing_names() | failed_names()
    queue, seen = [], set()
    for g in games:
        key = g["name"].lower().strip()
        if key in skip or key in seen:
            continue
        seen.add(key)
        queue.append(g)
    if LIMIT:
        queue = queue[:LIMIT]
    if queue:
        check_dl(queue[0]["ipa"])
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue, f, ensure_ascii=False, indent=2)
    n = (len(queue) + BATCH_SIZE - 1) // BATCH_SIZE
    print(f"📋 {len(queue)} new games queued in {n} batch(es).")
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as f:
            f.write(f"batches={n}\ncount={len(queue)}\n")


def slug_of(name):
    return "".join(c for c in name if c.isalnum()).lower()


def adder():
    """admin_adder.py بە هەمان لۆگینەوە دەخاتە کار، بەبێ دەستکاریکردنی"""
    login()
    requests.Session = lambda: SESSION  # کووکییەکان تەنها بۆ ماڵپەڕی خۆت دەنێردرێن
    sys.argv = ["admin_adder.py"]
    runpy.run_path("admin_adder.py", run_name="__main__")


def batch(i):
    with open(QUEUE_FILE, encoding="utf-8") as f:
        queue = json.load(f)
    chunk = queue[i * BATCH_SIZE:(i + 1) * BATCH_SIZE]
    if not chunk:
        sys.exit(1)
    env = os.environ.copy()
    for n in range(1, BATCH_SIZE + 1):
        env[f"APP{n}_NAME"] = chunk[n - 1]["name"] if n <= len(chunk) else ""
        env[f"APP{n}_IPA"] = chunk[n - 1]["ipa"] if n <= len(chunk) else ""
    if os.path.exists("temp_app.json"):
        os.remove("temp_app.json")
    subprocess.run([sys.executable, os.path.abspath(__file__), "adder"], env=env, check=True)

    with open("temp_app.json", encoding="utf-8") as f:
        apps = json.load(f)
    descs = {g["name"]: g["desc"] for g in chunk}  # بە ناو، نەک بە ڕیز
    kept = []
    for app in apps:
        # هەمان ناوی فایل کە admin_adder.py دروستی کردووە (بۆ ناوی کوردی/عەرەبیش)
        path = "ipas/" + app["install_url"].rsplit("/", 1)[1]
        if not zipfile.is_zipfile(path):
            if os.path.exists(path):
                os.remove(path)
            print(f"⚠️ IPA download failed, skipped: {app['name']}")
            with open(FAILED_FILE, "a", encoding="utf-8") as ff:
                ff.write(app["name"] + "\n")
            continue
        if descs.get(app["name"]):  # وەسفی ڕاستەقینەی ماڵپەڕەکە بپارێزە
            app["localizedDescription"] = descs[app["name"]]
        kept.append(app)
    if not kept:
        print("⚠️ Nothing usable in this batch.")
        sys.exit(1)
    with open("temp_app.json", "w", encoding="utf-8") as f:
        json.dump(kept, f, ensure_ascii=False, indent=4)
    print(f"✅ Batch {i}: {len(kept)}/{len(chunk)} games ready.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "prepare":
        prepare()
    elif len(sys.argv) > 1 and sys.argv[1] == "adder":
        adder()
    elif len(sys.argv) > 2 and sys.argv[1] == "batch":
        batch(int(sys.argv[2]))
    else:
        print(__doc__)
