#!/usr/bin/env python3
"""Public vacancy index. Polite, bounded HTML crawler; no sign-in, no CAPTCHA bypass."""
import concurrent.futures as cf
import datetime as dt
import hashlib, json, re, shutil, sys, threading, time
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote
from urllib.robotparser import RobotFileParser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "notices.json"
CONFIG = ROOT / "sources.json"
REGISTRY = ROOT / "local_levels.json"
PROVINCES = {"कोशी प्रदेश":137,"मधेश प्रदेश":136,"बागमती प्रदेश":119,"गण्डकी प्रदेश":85,"लुम्बिनी प्रदेश":109,"कर्णाली प्रदेश":79,"सुदूरपश्चिम प्रदेश":88}
UA = "VacancyNoticeBot/1.0 (+https://github.com/harryport11/vacancynotice.com)"
LOCAL = "स्थानीय तह"
FED = "संघीय निकाय"
PROV = "प्रदेश लोक सेवा"
PUBLIC = "सार्वजनिक संस्थान"
NOC_HOST = "noc.org.np"
NOC_NAME = "नेपाल आयल निगम लिमिटेड"
NOC_URL = "https://noc.org.np/notices/category/vacancy-notice"
NOC_ALIASES = "Nepal Oil Corporation Limited NOC nepaloil"
NOW = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
TEXT = re.compile(r"\s+")
POS = re.compile(r"पद\s*प[ूु]र्त[िी]|पद\s*पूर्ती|रिक्त\s*पद|दरखास्त\s*(?:आह्वान|आव्हान|आव्‍हान|माग|दिने)|आवेदन\s*(?:आह्वान|आव्हान|माग)|करार(?:मा|को|बाट)?\s*(?:सेवा|नियुक्ति|पद|कर्मचारी|भर्ना|नियुक्त|लिने)|(?:सेवा|पद).{0,24}करारमा|जनशक्ति\s*(?:माग|आवश्यक)|(?:विज्ञापन|बिज्ञापन)\s*(?:आह्वान|आव्हान)|सेवा\s*करार|कर्मचारी\s*(?:आवश्यक|माग|भर्ना)|शिक्षक\s*(?:आवश्यक|माग|भर्ना)|नयाँ\s*भर्ना|खुला.{0,45}(?:विज्ञापन|प्रतियोगिता)|(?:परीक्षा|पद).{0,30}(?:विज्ञापन|बिज्ञापन)|(?:विज्ञापन|बिज्ञापन).{0,30}(?:पद|खुला)|\bvacanc(?:y|ies)\b|\bjob\s*(?:opening|vacancy|advertisement|notice)|\brecruitment\s*(?:notice|advertisement)|\bcall\s+for\s+applications\b|\bcareer\s+opportunities\b", re.I)
NEG = re.compile(r"नतिजा|सिफारिस|स्वीकृत\s*नामावली|अन्तर्वार्ता|अन्तरवार्ता|परीक्षा\s*(?:केन्द्र|भवन|कार्यक्रम|तालिका)|परीक्षाफल|पाठ्यक्रम|बढुवा|बोलपत्र|टेन्डर|ठेक्का|खरिद\s*सम्बन्धी|छनौट\s*सूची|लिखित\s*परीक्षाको\s*नतिजा|मेरिट\s*लिस्ट|shortlist|result|syllabus|interview|exam\s*(?:schedule|center)|tender|procurement|promotion|admit\s*card", re.I)
NAV = re.compile(r"^\s*(?:सूचना(?:हरू|हरु)?|सूचना तथा समाचार|विज्ञापन(?:हरू|हरु)?|पदपूर्ति(?: सूचना)?|vacanc(?:y|ies)(?: notice[s]?)?|career[s]?|notices?(?: and news)?|advertisements?|recruitment|see more|read more|view all|विस्तृत|थप हेर्नुहोस्|download|pdf|click here|यहाँ क्लिक गर्नुहोस्)\s*$", re.I)
SECTION = re.compile(r"vacanc|advertise|notice|career|recruit|job|suchana|सूचना|विज्ञापन|बिज्ञापन|भर्ना|पदपूर्ति|दरखास्त|समाचार", re.I)
DATE = re.compile(r"(?<!\d)(?:20[0-9]{2}|२०[०-९]{2})[./-](?:[0-9०-९]{1,2})[./-](?:[0-9०-९]{1,2})(?!\d)")
OFFICIAL_EXACT = {"noc.org.np","ntc.net.np","nrb.org.np","nea.org.np","tu.edu.np","ku.edu.np","nac.com.np","nac.org.np","nepalairlines.com.np","ntc.net.np","rbb.com.np","nepalbank.com.np","adbl.gov.np","epf.org.np","nlk.org.np","civilservicehospital.gov.np"}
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
        for i in range(1,52):
            try:
                soup,final=fetch("https://mofaga.gov.np/local-contact?page="+str(i))
                out.update(parse(soup,final))
            except Exception as e:
                print("directory page",i,type(e).__name__,file=sys.stderr)
                break
    if not out:raise RuntimeError("No local-level URLs found")
    return list(out.values())
# Website names confirmed from official directories and source websites:
# https://daokavrepalanchok.moha.gov.np/page/upaya-ga-l-kahara
# https://moial.bagamati.gov.np/pages/ministry-address/
# https://infobank.bagamati.gov.np/ ; historical ministries retain their old-source labels.
# https://apf.gov.np/ ; https://www.nrb.org.np/
AGENCY_NAMES = {
    NOC_HOST: NOC_NAME,
    "mocat.bagamati.gov.np": "संस्कृति तथा पर्यटन मन्त्रालय, बागमती प्रदेश",
    "moeap.bagamati.gov.np": "आर्थिक मामिला तथा योजना मन्त्रालय, बागमती प्रदेश",
    "moial.bagamati.gov.np": "आन्तरिक मामिला, कानून तथा सहकारी मन्त्रालय, बागमती प्रदेश",
    "mosd.bagamati.gov.np": "स्वास्थ्य तथा सामाजिक विकास मन्त्रालय (सामाजिक क्षेत्र), बागमती प्रदेश",
    "mowsei.bagamati.gov.np": "खानेपानी, ऊर्जा तथा सिँचाइ मन्त्रालय, बागमती प्रदेश",
    "ocs.bagamati.gov.np": "प्रदेश प्रमुखको कार्यालय, बागमती प्रदेश",
    "pradeshsabha.bagamati.gov.np": "प्रदेश सभा सचिवालय, बागमती प्रदेश",
    "mofe.bagamati.gov.np": "कृषि, पशुपन्छी, वन तथा वातावरण मन्त्रालय (वन क्षेत्र), बागमती प्रदेश",
    "moh.bagamati.gov.np": "स्वास्थ्य तथा सामाजिक विकास मन्त्रालय (स्वास्थ्य क्षेत्र), बागमती प्रदेश",
    "moics.bagamati.gov.np": "उद्योग, वाणिज्य तथा आपूर्ति मन्त्रालय, बागमती प्रदेश",
    "molet.bagamati.gov.np": "श्रम, रोजगार तथा यातायात मन्त्रालय, बागमती प्रदेश",
    "molmac.bagamati.gov.np": "कृषि तथा पशुपन्छी विकास मन्त्रालय, बागमती प्रदेश",
    "molmcpa.bagamati.gov.np": "भूमि व्यवस्था, सहकारी तथा गरिबी निवारण मन्त्रालय, बागमती प्रदेश",
    "moyas.bagamati.gov.np": "युवा तथा खेलकुद मन्त्रालय, बागमती प्रदेश",
    "aicc.gov.np": "कृषि सूचना तथा सञ्चार केन्द्र (पुरानो स्रोत)",
    "cadp.gov.np": "व्यावसायिक कृषि विकास आयोजना (पुरानो स्रोत)",
    "moac.gov.np": "कृषि तथा सहकारी मन्त्रालय (पुरानो स्रोत)",
    "mocs.gov.np": "वाणिज्य तथा आपूर्ति मन्त्रालय (पुरानो स्रोत)",
    "mod.gov.np": "रक्षा मन्त्रालय",
    "moe.gov.np": "शिक्षा तथा खेलकुद मन्त्रालय (पुरानो स्रोत)",
    "mofa.gov.np": "परराष्ट्र मन्त्रालय",
    "mofald.gov.np": "संघीय मामिला तथा स्थानीय विकास मन्त्रालय (पुरानो स्रोत)",
    "mofsc.gov.np": "वन तथा भू-संरक्षण मन्त्रालय (पुरानो स्रोत)",
    "moga.gov.np": "सामान्य प्रशासन मन्त्रालय (पुरानो स्रोत)",
    "moh.gov.np": "स्वास्थ्य तथा जनसंख्या मन्त्रालय (पुरानो स्रोत)",
    "moic.gov.np": "सूचना तथा सञ्चार मन्त्रालय (पुरानो वेबसाइट)",
    "moir.gov.np": "सिँचाइ मन्त्रालय (पुरानो स्रोत)",
    "molrm.gov.np": "भूमिसुधार तथा व्यवस्थापन मन्त्रालय (पुरानो स्रोत)",
    "moppw.gov.np": "भौतिक योजना तथा निर्माण मन्त्रालय (पुरानो स्रोत)",
    "mowcsw.gov.np": "महिला, बालबालिका तथा समाज कल्याण मन्त्रालय (पुरानो स्रोत)",
    "nepal.gov.np": "नेपाल सरकार पोर्टल",
    "npc.gov.np": "राष्ट्रिय योजना आयोग",
    "opmcm.gov.np": "प्रधानमन्त्री तथा मन्त्रिपरिषद्को कार्यालय",
    "peace.gov.np": "शान्ति तथा पुनर्निर्माण मन्त्रालय (पुरानो स्रोत)",
    "apf.gov.np": "सशस्त्र प्रहरी बल, नेपाल",
    "bharna.apf.gov.np": "सशस्त्र प्रहरी बल, नेपाल",
    "nrb.org.np": "नेपाल राष्ट्र बैंक",
    "jobs.nrb.org.np": "नेपाल राष्ट्र बैंक"
}
AGENCY_GROUPS = {
    NOC_HOST: "noc",
    "apf.gov.np": "apf",
    "bharna.apf.gov.np": "apf",
    "nrb.org.np": "nrb",
    "jobs.nrb.org.np": "nrb"
}
URL_LABEL = re.compile(r"^(?:(?:https?://|www\.)\S+|[a-z0-9.-]+\.(?:gov|org|net|com|edu|mil)\.np(?:/\S*)?)$",re.I)
ORG_LABEL = re.compile(r"मन्त्रालय|आयोग|कार्यालय|विभाग|निर्देशनालय|संस्थान|केन्द्र|प्रतिष्ठान|परिषद्?|प्राधिकरण|बोर्ड|आयोजना|प्रहरी|सेना|बैंक|सरकार|सचिवालय|ministry|commission|office|department|directorate|authority|board|centre|center|project|bank|police|army",re.I)

def url_label(name):
    return bool(URL_LABEL.fullmatch(clean(name)))

def directory_label(anchor,url):
    # Prefer a curated name; otherwise read an unambiguous adjacent office name
    # from the directory's row or a name immediately preceding a URL-only paragraph.
    h=host(url)
    if h in AGENCY_NAMES:return AGENCY_NAMES[h]
    name=clean(anchor.get_text(" ",strip=True))
    if not url_label(name):return name
    def usable(v):
        return 5<=len(v)<=180 and not url_label(v) and not NAV.fullmatch(v) and bool(ORG_LABEL.search(v))
    row=anchor.find_parent("tr")
    if row:
        candidates={clean(td.get_text(" ",strip=True)) for td in row.find_all("td",recursive=False)}
        candidates={v for v in candidates if usable(v)}
        if len(candidates)==1:return next(iter(candidates))
    block=anchor.find_parent(["p","li"])
    if block and clean(block.get_text(" ",strip=True))==name:
        previous=block.find_previous_sibling()
        if previous and previous.name in {"p","li","h2","h3","h4","h5","strong"} and not previous.select_one("a[href]"):
            candidate=clean(previous.get_text(" ",strip=True))
            if usable(candidate):return candidate
    # Keep the source registered for checking; don't claim a name we cannot verify.
    return name

def apply_agency_labels(sources):
    for s in sources.values():
        h=host(s["url"])
        if s.get("category")==LOCAL:
            continue
        if h in AGENCY_NAMES:
            s["name"]=AGENCY_NAMES[h]
            s["name_verified"]=True
            if h.endswith(".bagamati.gov.np"):
                s["category"]="प्रदेश";s["province"]="बागमती प्रदेश"
            if h in {"apf.gov.np","bharna.apf.gov.np"}:
                s["category"]="सुरक्षा निकाय";s["province"]="राष्ट्रिय"
        elif url_label(s.get("name","")) or not clean(s.get("name","")):
            s["name_verified"]=False
        if h in AGENCY_GROUPS:s["agency_group"]=AGENCY_GROUPS[h]
        if h == NOC_HOST:
            s.update(name=NOC_NAME,category=PUBLIC,province="राष्ट्रिय",name_verified=True,search_aliases=NOC_ALIASES)

def reconcile_notice_labels(notices,sources):
    for n in notices.values():
        s=sources.get(n.get("source_id"))
        if s and s.get("category")!=LOCAL and s.get("name_verified") is True:
            n["organization"]=s["name"]
            n["category"]=s["category"]
            n["province"]=s["province"]

def discover_directory(url, province=None, domain=None):
    soup,final=fetch(url);out={}
    for a in soup.select("a[href]"):
        u=canonical(urljoin(final,a["href"])); name=directory_label(a,u);p=urlsplit(u)
        if allowed(u) and host(u)!=host(url) and len(name)>4 and not NAV.fullmatch(name):
            if domain and (not (host(u)==domain or host(u).endswith("."+domain)) or not re.search(r"मन्त्रालय|निर्देशनालय|आयोग|प्रतिष्ठान|ministry|directorate|commission|academy",name,re.I)):continue
            root=urlunsplit((p.scheme,p.netloc,"/","",""))
            if root not in out:out[root]=source(name,root,"प्रदेश" if province else FED,province or "राष्ट्रिय")
    return list(out.values())[:40] if domain else list(out.values())

# NOC's current official vacancy category is populated by JavaScript.
# Restrict the extraction to actual notice detail links in the listing's main
# section. The newest notice may combine promotion AND open recruitment.
NOC_OPEN = re.compile(r"open\s+(?:and|&)\s+inclusive\s+competitive\s+examinations?|खुला\s*[/, तथा र]+\s*समावेशी.{0,100}(?:दरखास्त|विज्ञापन|प्रतियोगिता)|खुला.{0,50}(?:प्रतियोगितात्मक|समावेशी).{0,100}(?:दरखास्त|विज्ञापन)", re.I)
NOC_NOT_AD = re.compile(r"नतिजा|सिफारिस|नामावली|अन्तर्वार्ता|अन्तरवार्ता|परीक्षा\s*(?:केन्द्र|भवन|कार्यक्रम|तालिका)|परीक्षाफल|पाठ्यक्रम|बोलपत्र|टेन्डर|shortlist|result|interview|syllabus|exam\s*(?:schedule|center)|admit\s*card|tender|procurement", re.I)
EN_DATE = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}\b", re.I)
def noc_notice_anchor(a, page):
    u=canonical(urljoin(page,a.get("href","")))
    path=urlsplit(u).path
    return u if allowed(u) and host(u)==NOC_HOST and path.startswith("/notices/") and not path.startswith("/notices/category/") and path.rstrip("/")!="/notices" else None
def noc_date(anchor,page):
    for node in [anchor]+list(anchor.parents)[:4]:
        if getattr(node,"name",None) in {"main","body","html","[document]"}:break
        linked={noc_notice_anchor(a,page) for a in node.select("a[href]")}
        if len(linked-{None})>1:break
        txt=clean(node.get_text(" ",strip=True))
        m=DATE.search(txt) or EN_DATE.search(txt)
        if m:return m.group()
    return None
def extract_noc(soup,page,s):
    notices={}
    for a in soup.select("main a[href]"):
        u=noc_notice_anchor(a,page)
        title=clean(a.get_text(" ",strip=True))
        if not u or len(title)<12 or len(title)>460 or NOC_NOT_AD.search(title):continue
        if not (NOC_OPEN.search(title) or (POS.search(title) and not NEG.search(title))):continue
        n=make_notice(title,u,s,noc_date(a,page));notices[n["id"]]=n
    return list(notices.values())
def render_noc(url):
    # The Linux GitHub Actions runner provides Chrome. Playwright is used only
    # for this public JS-rendered listing. No accounts, private APIs or bot bypass.
    from playwright.sync_api import sync_playwright
    delay=robots(url);time.sleep(delay)
    executable=next((p for name in ("google-chrome","google-chrome-stable","chromium","chromium-browser") if (p:=shutil.which(name))),None)
    with sync_playwright() as p:
        opts={"headless":True}
        if executable:opts["executable_path"]=executable
        browser=p.chromium.launch(**opts)
        try:
            context=browser.new_context(user_agent=UA, java_script_enabled=True, service_workers="block", accept_downloads=False)
            def route_request(route):
                req=route.request;h=host(req.url)
                if req.method!="GET" or not allowed(req.url) or not (h==NOC_HOST or h.endswith("."+NOC_HOST)) or req.resource_type in {"image","media","font"}:
                    route.abort()
                else:route.continue_()
            context.route("**/*",route_request)
            page=context.new_page()
            response=page.goto(url,wait_until="domcontentloaded",timeout=25000)
            if response and response.status in (401,403,429):raise PermissionError(f"HTTP {response.status}; not retried")
            if response and response.status>=400:raise RuntimeError(f"HTTP {response.status}")
            page.wait_for_selector('main a[href*="/notices/"]:not([href*="/category/"])',timeout=20000)
            if host(page.url)!=NOC_HOST:raise ValueError("non-official redirect")
            return BeautifulSoup(page.content(),"html.parser"),page.url
        finally:browser.close()
def crawl_noc(s):
    out=dict(s)
    try:
        soup,final=fetch(s["url"])
        # Avoid re-rendering when the full notice listing is already server-rendered.
        if not any(noc_notice_anchor(a,final) for a in soup.select("main a[href]")):
            soup,final=render_noc(s["url"])
        if not any(noc_notice_anchor(a,final) for a in soup.select("main a[href]")):
            raise RuntimeError("NOC vacancy listing did not expose notice links")
        items=extract_noc(soup,final,s)
        out.update(last_checked=NOW,status="ok",found=len(items));out.pop("error",None)
        return out,items
    except Exception as e:
        msg=str(e)[:300]
        out.update(last_checked=NOW,status="blocked" if isinstance(e,PermissionError) else "error",found=0,error=msg)
        return out,[]

def crawl(s):
    if host(s["url"])==NOC_HOST:return crawl_noc(s)
    seen=set(); all_notices={}; out=dict(s); errors=[]; queue=[s["url"]]; good=0
    # Homepage + up to 5 relevant public listings, per origin per run.
    while queue and len(seen)<6:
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
            if isinstance(e,PermissionError) and not good:break
    out["last_checked"]=NOW;out["status"]="ok" if good else ("blocked" if errors and any(x in errors[0] for x in ("robots.txt disallows","HTTP 401","HTTP 403","HTTP 429")) else "error")
    out["found"]=len(all_notices)
    if errors:out["error"]="; ".join(errors)[:300]
    else:out.pop("error",None)
    return out,list(all_notices.values())

def registry_sources():
    rows=json.loads(REGISTRY.read_text(encoding="utf-8"))["local_levels"]
    counts={p:sum(r["province"]==p for r in rows) for p in PROVINCES}
    if len(rows)!=753 or counts!=PROVINCES or len({r["key"] for r in rows})!=753 or len({host(r["url"]) for r in rows})!=753 or any(not allowed(r["url"]) for r in rows):
        raise ValueError("Local registry must contain all 753 distinct local levels across seven provinces")
    return [dict(source(r["name"],r["url"],LOCAL,r["province"],r["district"]),registry_key=r["key"],local_type=r["type"],slot=i%4) for i,r in enumerate(rows)]

def merge_source(current, fresh):
    # Registry identity and metadata are authoritative; retain previous check history.
    history={k:v for k,v in current.items() if k in {"status","last_checked","found","error"}}
    if current.get("url") and host(current["url"])!=host(fresh["url"]):
        history={}
    return {**fresh,**history}

def main():
    old=json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {"notices":[],"sources":[]}
    config=json.loads(CONFIG.read_text(encoding="utf-8"))
    prior={s["id"]:s for s in old.get("sources",[])}
    previous_by_key={s.get("registry_key"):s for s in prior.values() if s.get("registry_key")}
    registry_only="--registry-only" in sys.argv
    locals_=registry_sources()
    # Maintain known registry-key identity if a verified URL was updated on a preceding run.
    for s in locals_:
        previous=previous_by_key.get(s["registry_key"],{})
        if previous.get("directory_verified") and allowed(previous.get("url","")):
            s["url"]=previous["url"];s["id"]=previous["id"];s["directory_verified"]=True

    directory_status="७५३/७५३ स्थानीय तह · ७/७ प्रदेश · स्थायी सूची"
    if not registry_only:
        try:
            official=discover_local()
            # Only use unambiguous municipality+district matches; never shrink the bundled list.
            def key(x):
                return (re.sub(r"\s+","",clean(x.get("name"))),re.sub(r"\s+","",clean(x.get("district"))))
            matches={}
            for x in official:matches.setdefault(key(x),[]).append(x)
            existing_hosts={host(s["url"]) for s in locals_}
            refreshed=0
            for s in locals_:
                possible=matches.get(key(s),[])
                if len(possible)!=1:continue
                x=possible[0]
                h=host(x["url"])
                if h==host(s["url"]) or h not in existing_hosts:
                    existing_hosts.discard(host(s["url"]))
                    existing_hosts.add(h)
                    s["url"]=x["url"]
                    s["directory_verified"]=True
                    refreshed+=1
            directory_status+=f" · मन्त्रालय सूचीसँग {refreshed} मिलान"
        except Exception as e:
            directory_status+=" · मन्त्रालय सूची बन्द/अनुपलब्ध, स्थायी सूची प्रयोग"
            print("local directory",str(e),file=sys.stderr)
    # Replace old local entries with the exact registry. Preserve all non-local sources.
    sources={k:v for k,v in prior.items() if v["category"]!=LOCAL}
    for item in config["sources"]:
        s=source(*item);sources[s["id"]]=merge_source(prior.get(s["id"],{}),s)
    for s in locals_:
        previous=previous_by_key.get(s["registry_key"],prior.get(s["id"],{}))
        sources[s["id"]]=merge_source(previous,s)
    if not registry_only:
        for url in config.get("directories",[]):
            try:
                for s in discover_directory(url):sources.setdefault(s["id"],s)
            except Exception as e:print("directory",url,type(e).__name__,file=sys.stderr)
        for province,url,domain in config.get("province_directories",[]):
            try:
                for s in discover_directory(url,province,domain):
                    if s["id"] not in sources or sources[s["id"]].get("category")==FED:
                        sources[s["id"]]=merge_source(sources.get(s["id"],{}),s)
            except Exception as e:print("province directory",url,type(e).__name__,file=sys.stderr)
    apply_agency_labels(sources)
    notices={n["id"]:n for n in old.get("notices",[])}
    if not registry_only:
        # Four balanced six-hour batches: every local level is targeted at least once per day.
        slot=dt.datetime.now(dt.timezone.utc).hour//6
        targets=[s for s in sources.values() if s["category"]!=LOCAL or s.get("slot")==slot or "--all" in sys.argv]
        # Persist a registry even when individual sites time out or reject the request.
        with cf.ThreadPoolExecutor(max_workers=24) as pool:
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
    reconcile_notice_labels(notices,sources)
    result={**old,"updated_at":old.get("updated_at") if registry_only else NOW,"registry_updated_at":NOW,"directory_status":directory_status,"notices":sorted(notices.values(),key=lambda n:n["first_seen"],reverse=True),"sources":sorted(sources.values(),key=lambda s:(s["category"],s["name"]))}
    tmp=DATA.with_suffix(".tmp");tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(DATA)
    print(f"Collected {len(notices)} notices across {len(sources)} registered sources")
if __name__=="__main__":main()
