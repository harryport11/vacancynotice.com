#!/usr/bin/env python3
"""Public vacancy index. Polite, bounded HTML crawler; no sign-in, no CAPTCHA bypass."""
import concurrent.futures as cf
import datetime as dt
import hashlib, json, re, sys, threading, time
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote
from urllib.robotparser import RobotFileParser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "notices.json"
CONFIG = ROOT / "sources.json"
UA = "VacancyNoticeBot/1.0 (+https://github.com/harryport11/vacancynotice)"
LOCAL = "स्थानीय तह"
FED = "संघीय निकाय"
PROV = "प्रदेश लोक सेवा"
PUBLIC = "सार्वजनिक संस्थान"
NOW = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
TEXT = re.compile(r"\s+")
POS = re.compile(r"पद\s*पूर्ति|पदपूर्ती|रिक्त\s*पद|दरखास्त\s*(?:आह्वान|आव्हान|आव्‍हान|माग|दिने)|आवेदन\s*(?:आह्वान|आव्हान|माग)|करार\s*(?:सेवा|नियुक्ति|पद|कर्मचारी)|सेवा\s*करार|कर्मचारी\s*(?:आवश्यक|माग|भर्ना)|शिक्षक\s*(?:आवश्यक|माग|भर्ना)|नयाँ\s*भर्ना|खुला.{0,45}(?:विज्ञापन|प्रतियोगिता)|(?:परीक्षा|पद).{0,30}(?:विज्ञापन|बिज्ञापन)|(?:विज्ञापन|बिज्ञापन).{0,30}(?:पद|खुला)|\bvacanc(?:y|ies)\b|\bjob\s*(?:opening|vacancy|advertisement|notice)|\brecruitment\s*(?:notice|advertisement)|\bcall\s+for\s+applications\b|\bcareer\s+opportunities\b", re.I)
NEG = re.compile(r"नतिजा|सिफारिस|स्वीकृत\s*नामावली|अन्तर्वार्ता|अन्तरवार्ता|परीक्षा\s*(?:केन्द्र|भवन|कार्यक्रम|तालिका)|परीक्षाफल|पाठ्यक्रम|बढुवा|बोलपत्र|टेन्डर|ठेक्का|खरिद\s*सम्बन्धी|छनौट\s*सूची|लिखित\s*परीक्षाको\s*नतिजा|मेरिट\s*लिस्ट|shortlist|result|syllabus|interview|exam\s*(?:schedule|center)|tender|procurement|promotion|admit\s*card", re.I)
NAV = re.compile(r"^\s*(?:सूचना(?:हरू|हरु)?|सूचना तथा समाचार|विज्ञापन(?:हरू|हरु)?|पदपूर्ति(?: सूचना)?|vacanc(?:y|ies)(?: notice[s]?)?|career[s]?|notices?(?: and news)?|advertisements?|recruitment|see more|read more|view all|विस्तृत|थप हेर्नुहोस्|download|pdf|click here|यहाँ क्लिक गर्नुहोस्)\s*$", re.I)
SECTION = re.compile(r"vacanc|advertise|notice|career|recruit|job|suchana|सूचना|विज्ञापन|बिज्ञापन|भर्ना|पदपूर्ति|दरखास्त|समाचार", re.I)
DATE = re.compile(r"(?<!\d)(?:20[0-9]{2}|२०[०-९]{2})[./-](?:[0-9०-९]{1,2})[./-](?:[0-9०-९]{1,2})(?!\d)")
OFFICIAL_EXACT = {"ntc.net.np","nrb.org.np","nea.org.np","tu.edu.np","ku.edu.np","nac.com.np","nac.org.np","nepalairlines.com.np","ntc.net.np","rbb.com.np","nepalbank.com.np","adbl.gov.np","epf.org.np","nlk.org.np","civilservicehospital.gov.np"}
TLS = threading.local()
ROBOT_CACHE = {}; LOCK = threading.Lock()

def clean(v): return TEXT.sub(" ",str(v or "").replace("\u200d","").replace("\u200c","")).strip()
def host(url):
    try:return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:return ""
def allowed(u):
    try:
        x=urlsplit(u); h=host(u)
        return x.scheme in {"https","http"} and not x.username and not x.password and x.port in {None,80,443} and (h.endswith(".gov.np") or h.endswith(".mil.np") or any(h==d or h.endswith("."+d) for d in OFFICIAL_EXACT))
    except ValueError:return False
def canonical(u):
    try:
        p=urlsplit(u); return urlunsplit((p.scheme,p.netloc,p.path or "/",p.query,""))
    except ValueError:return ""
def session():
    if not hasattr(TLS,"session"):
        TLS.session=requests.Session();TLS.session.headers.update({"User-Agent":UA,"Accept":"text/html,application/xhtml+xml;q=0.9,*/*;q=0.1"})
    return TLS.session
def request(url, max_bytes=2500000):
    # Redirects are handled explicitly so external and non-official URLs are not followed.
    for _ in range(5):
        if not allowed(url):raise ValueError("non-official URL")
        with session().get(url,timeout=(7,15),stream=True,allow_redirects=False) as response:
            if response.is_redirect:
                url=urljoin(url,response.headers["Location"]);continue
            if response.status_code in (401,403,429):raise PermissionError(f"HTTP {response.status_code}; not retried")
            response.raise_for_status()
            content=b""
            for chunk in response.iter_content(65536):
                content+=chunk
                if len(content)>max_bytes:raise ValueError("page too large")
            return content,response.url,response.headers.get("Content-Type","")
    raise ValueError("too many redirects")
def robots(url):
    p=urlsplit(url); origin=f"{p.scheme}://{p.netloc}"
    with LOCK:r=ROBOT_CACHE.get(origin)
    if r is None:
        r=RobotFileParser(); r.set_url(origin+"/robots.txt")
        try:
            raw,_,_=request(origin+"/robots.txt",250000); r.parse(raw.decode("utf-8","replace").splitlines())
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code in (404,410):r.parse([])
            else:raise PermissionError("robots.txt unavailable")
        except Exception as e:raise PermissionError("robots.txt unavailable") from e
        with LOCK:ROBOT_CACHE[origin]=r
    if not r.can_fetch(UA,url):raise PermissionError("robots.txt disallows access")
    return max(0.6,r.crawl_delay(UA) or r.crawl_delay("*") or 0.6)
def fetch(url):
    delay=robots(url);time.sleep(delay)
    raw,final,ct=request(url)
    if "pdf" in ct.lower() or raw[:4]==b"%PDF":raise ValueError("PDF listing; use official source")
    return BeautifulSoup(raw,"html.parser"),final
def source(name,url,category,province="राष्ट्रिय",district=""):
    return {"id":hashlib.sha256(host(url).encode()).hexdigest()[:16],"name":name,"url":url,"category":category,"province":province,"district":district,"status":"pending"}
def make_notice(title,url,s,published=None):
    return {"id":hashlib.sha256((s["id"]+"|"+canonical(url)+"|"+clean(title).casefold()).encode()).hexdigest()[:24],"title":clean(title),"url":canonical(url),"organization":s["name"],"source_id":s["id"],"category":s["category"],"province":s["province"],"district":s.get("district",""),"published":published or None,"first_seen":NOW,"last_seen":NOW}
def get_date(node):
    # Dates are copied verbatim; never infer an application deadline.
    if not node:return None
    t=clean(node.get_text(" ",strip=True))
    m=DATE.search(t);return m.group() if m else None
def extract(soup,page_url,s):
    found={}; sections=[]
    for a in soup.select("a[href]"):
        url=canonical(urljoin(page_url,a.get("href","")))
        if not url or not allowed(url) or url==canonical(page_url):continue
        title=clean(a.get_text(" ",strip=True) or a.get("title") or a.get("aria-label") or "")
        # Table rows may place the title in another cell and only a PDF icon/link in this cell.
        row=a.find_parent("tr")
        if not title or NAV.fullmatch(title) or len(title)<5:
            if row:
                cells=[clean(c.get_text(" ",strip=True)) for c in row.find_all("td",recursive=False)]
                candidates=[c for c in cells if POS.search(c) and not NEG.search(c)]
                if candidates:title=max(candidates,key=len)
        if len(title)>=12 and len(title)<=460 and POS.search(title) and not NEG.search(title) and not NAV.fullmatch(title):
            # Avoid a menu item that links to a category instead of an actual notice.
            if a.find_parent(["nav","header","footer"]) is None:
                n=make_notice(title,url,s,get_date(row) if row else get_date(a.find_parent(["li","article"])))
                found[n["id"]]=n
        if host(url)==host(page_url) and not urlsplit(url).path.lower().endswith((".pdf",".jpg",".jpeg",".png",".doc",".docx",".xlsx",".zip")) and SECTION.search(title+" "+unquote(urlsplit(url).path)):
            if (NAV.fullmatch(title) or len(title)<46) and not NEG.search(title):
                score=3 if re.search("vacanc|career|recruit|विज्ञापन|बिज्ञापन|पदपूर्ति|भर्ना",title,re.I) else 1
                sections.append((score,url))
    return list(found.values()),[u for _,u in sorted(set(sections),reverse=True)]

def discover_local():
    directory="https://mofaga.gov.np/local-contact?visible=753"
    def parse(soup,page_url):
        out={}
        for tr in soup.select("table tr"):
            cells=tr.find_all("td",recursive=False)
            if len(cells)<5:continue
            province,name,district=(clean(cells[i].get_text(" ",strip=True)) for i in (1,2,3))
            anchors=cells[4].select("a[href]")
            for a in anchors:
                u=canonical(urljoin(page_url,a["href"]))
                if allowed(u) and host(u)!=host(directory) and name:
                    p=urlsplit(u);u=urlunsplit((p.scheme,p.netloc,"/","",""))
                    x=source(name,u,LOCAL,province,district);out[x["id"]]=x;break
        return out
    soup,final=fetch(directory);out=parse(soup,final)
    if len(out)<700:
        for i in range(1,51):
            try:
                soup,final=fetch("https://mofaga.gov.np/local-contact?page="+str(i))
                out.update(parse(soup,final))
            except Exception as e:print("directory page",i,type(e).__name__,file=sys.stderr)
    if not out:raise RuntimeError("No local-level URLs found")
    return list(out.values())
def discover_directory(url):
    soup,final=fetch(url);out={}
    for a in soup.select("a[href]"):
        u=canonical(urljoin(final,a["href"])); name=clean(a.get_text(" ",strip=True));p=urlsplit(u)
        if allowed(u) and host(u)!=host(url) and len(name)>4 and not NAV.fullmatch(name):
            root=urlunsplit((p.scheme,p.netloc,"/","",""))
            if root not in out:out[root]=source(name,root,FED)
    return list(out.values())
def crawl(s):
    seen=set(); all_notices={}; out=dict(s); errors=[]; queue=[s["url"]]; good=0
    # Homepage + up to 3 relevant public listings, per origin per run.
    while queue and len(seen)<4:
        u=queue.pop(0)
        if u in seen:continue
        seen.add(u)
        try:
            soup,final=fetch(u);good+=1
            notices,sections=extract(soup,final,s)
            for n in notices:all_notices[n["id"]]=n
            queue.extend(x for x in sections if x not in seen and x not in queue)
        except Exception as e:
            errors.append(str(e)[:160])
            if isinstance(e,PermissionError):break
    out["last_checked"]=NOW;out["status"]="ok" if good else ("blocked" if errors and "robots.txt disallows" in errors[0] else "error")
    out["found"]=len(all_notices)
    if errors:out["error"]="; ".join(errors)[:300]
    else:out.pop("error",None)
    return out,list(all_notices.values())

def main():
    old=json.loads(DATA.read_text()) if DATA.exists() else {"notices":[],"sources":[]}
    config=json.loads(CONFIG.read_text())
    sources={s["id"]:s for s in old.get("sources",[])}
    for item in config["sources"]:
        s=source(*item);sources[s["id"]]={**s,**sources.get(s["id"],{})}
    try:
        local=discover_local()
        for s in local:sources[s["id"]]={**s,**sources.get(s["id"],{})}
        directory_status=f"मन्त्रालयको सूचीबाट {len(local)} स्थानीय तहको वेबसाइट पहिचान"
    except Exception as e:directory_status="स्थानीय तह सूची जाँच असफल; पुराना स्रोत यथावत";print(str(e),file=sys.stderr)
    for url in config.get("directories",[]):
        try:
            for s in discover_directory(url):sources.setdefault(s["id"],s)
        except Exception as e:print("directory",url,type(e).__name__,file=sys.stderr)
    notices={n["id"]:n for n in old.get("notices",[])}
    # Each local source is assigned to one of four six-hour slots; all are targeted daily.
    slot=int(dt.datetime.now(dt.timezone.utc).hour//6)
    targets=[s for s in sources.values() if s["category"]!=LOCAL or int(s["id"],16)%4==slot or not s.get("last_checked")]
    if "--all" in sys.argv:targets=list(sources.values())
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        futures={pool.submit(crawl,s):s for s in targets}
        for future in cf.as_completed(futures):
            s=futures[future]
            try:updated,items=future.result()
            except Exception as e:updated={**s,"last_checked":NOW,"status":"error","error":str(e)[:180]};items=[]
            sources[s["id"]]=updated
            for n in items:
                existing=notices.get(n["id"])
                if existing:n["first_seen"]=existing["first_seen"]
                notices[n["id"]]=n
            print(updated["status"],s["name"],len(items),flush=True)
    result={"updated_at":NOW,"directory_status":directory_status,"notices":sorted(notices.values(),key=lambda n:n["first_seen"],reverse=True),"sources":sorted(sources.values(),key=lambda s:(s["category"],s["name"]))}
    tmp=DATA.with_suffix(".tmp");tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(DATA)
    print(f"Collected {len(notices)} notices across {len(sources)} registered sources")
if __name__=="__main__":main()
