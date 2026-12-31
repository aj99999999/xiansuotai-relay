import json, requests
from pathlib import Path
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
tests = {
 "rss_plain": "https://www.theguardian.com/world/rss",
 "rss_accept": "https://www.theguardian.com/world/rss",
 "rss_xml": "https://www.theguardian.com/world/rss.xml",
 "rss_international": "https://www.theguardian.com/international/rss",
 "api_test_world": "https://content.guardianapis.com/world?api-key=test&show-fields=trailText,thumbnail&page-size=3",
 "api_test_search": "https://content.guardianapis.com/search?section=world&api-key=test&show-fields=trailText,thumbnail&page-size=3&order-by=newest",
 "google_news": "https://news.google.com/rss/search?q=site:theguardian.com+world&hl=en-US&gl=US&ceid=US:en",
}
out={}
for name,url in tests.items():
    h={"User-Agent":UA}
    if name=="rss_accept": h["Accept"]="application/rss+xml, application/xml;q=0.9, */*;q=0.8"
    try:
        r=requests.get(url,headers=h,timeout=12)
        out[name]={"status":r.status_code,"len":len(r.content),"ctype":r.headers.get("content-type",""),"head":r.text[:160]}
    except Exception as e:
        out[name]={"error":f"{type(e).__name__}: {e}"}
Path("data/probe.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
print(json.dumps(out,ensure_ascii=False))
