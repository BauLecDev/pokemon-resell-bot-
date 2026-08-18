import os, sqlite3, threading, time, re, unicodedata, hashlib, json, csv
from datetime import datetime
import requests, streamlit as st

DB=os.getenv("DATABASE_PATH","pokemon_v3.db")
def conn():
    c=sqlite3.connect(DB,check_same_thread=False); c.row_factory=sqlite3.Row; return c
def init():
    c=conn()
    c.execute("""CREATE TABLE IF NOT EXISTS cards(
      id INTEGER PRIMARY KEY, name TEXT, set_name TEXT, number TEXT, lang TEXT,
      rarity TEXT, grade TEXT, condition TEXT, canonical TEXT UNIQUE)""")
    c.execute("""CREATE TABLE IF NOT EXISTS searches(
      id INTEGER PRIMARY KEY, query TEXT, created_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS listings(
      id INTEGER PRIMARY KEY, fp TEXT UNIQUE, search_id INTEGER, marketplace TEXT,
      title TEXT, price REAL, shipping REAL, url TEXT, currency TEXT,
      condition TEXT, seller_score REAL, fetched_at TEXT)""")
    c.commit(); c.close()
init()

def norm(s):
    s=unicodedata.normalize("NFKD",s or "")
    s="".join(x for x in s if not unicodedata.combining(x))
    return re.sub(r"\s+"," ",re.sub(r"[^a-z0-9/.-]+"," ",s.lower())).strip()

def parse_query(q):
    n=norm(q)
    out={"name":"","set_name":"","number":"","lang":"","rarity":"","grade":"","condition":""}
    m=re.search(r"\b(\d{1,3})\s*/\s*(\d{1,3})\b",n)
    if m: out["number"]=f"{m.group(1)}/{m.group(2)}"
    for k,v in [("psa","PSA"),("cgc","CGC"),("bgs","BGS"),("beckett","BGS")]:
        if k in n: out["grade"]=v
    for k,v in [("fr","FR"),("francais","FR"),("french","FR"),("en","EN"),("english","EN"),
                ("anglais","EN"),("jp","JP"),("japonais","JP"),("japanese","JP")]:
        if re.search(rf"\b{re.escape(k)}\b",n): out["lang"]=v
    for k,v in [("near mint","NM"),("nm","NM"),("excellent","EX"),("played","PL"),("damaged","DMG")]:
        if k in n: out["condition"]=v
    # Name = terms before obvious card metadata.
    stop={"psa","cgc","bgs","fr","francais","french","en","english","anglais","jp","japonais",
          "japanese","near","mint","nm","excellent","played","damaged","151","holo","reverse","foil"}
    name=re.sub(r"\b\d{1,3}\s*/\s*\d{1,3}\b","",n)
    name=" ".join(x for x in name.split() if x not in stop and not x.isdigit())
    out["name"]=name.strip()
    return out

def ebay_token():
    cid,sec=os.getenv("EBAY_CLIENT_ID"),os.getenv("EBAY_CLIENT_SECRET")
    if not cid or not sec: return None
    import base64
    basic=base64.b64encode(f"{cid}:{sec}".encode()).decode()
    host=os.getenv("EBAY_IDENTITY_HOST","https://api.ebay.com")
    r=requests.post(host+"/identity/v1/oauth2/token",
      headers={"Authorization":"Basic "+basic,"Content-Type":"application/x-www-form-urlencoded"},
      data={"grant_type":"client_credentials","scope":"https://api.ebay.com/oauth/api_scope"},timeout=20)
    r.raise_for_status(); return r.json()["access_token"]

def ebay(q,limit=100):
    tok=ebay_token()
    if not tok:return []
    host=os.getenv("EBAY_API_HOST","https://api.ebay.com")
    r=requests.get(host+"/buy/browse/v1/item_summary/search",
      headers={"Authorization":"Bearer "+tok,"X-EBAY-C-MARKETPLACE-ID":os.getenv("EBAY_MARKETPLACE","EBAY_FR")},
      params={"q":q,"limit":min(limit,200),"sort":"price"},timeout=20)
    r.raise_for_status(); arr=[]
    for x in r.json().get("itemSummaries",[]):
        p=x.get("price",{}); sh=(x.get("shippingOptions") or [{}])[0].get("shippingCost",{}).get("value",0) or 0
        arr.append({"marketplace":"eBay","title":x.get("title",""),"price":float(p.get("value",0)),
                    "shipping":float(sh),"currency":p.get("currency","EUR"),"url":x.get("itemWebUrl",""),
                    "condition":x.get("condition",""),"seller_score":float((x.get("seller") or {}).get("feedbackPercentage",0) or 0)})
    return arr

def generic(q):
    u=os.getenv("MARKETPLACE_API_URL")
    if not u:return []
    r=requests.get(u,params={"q":q},timeout=20);r.raise_for_status()
    return [{"marketplace":x.get("marketplace","API"),"title":x.get("title",""),
      "price":float(x.get("price",0)),"shipping":float(x.get("shipping",0) or 0),
      "currency":x.get("currency","EUR"),"url":x.get("url",""),
      "condition":x.get("condition",""),"seller_score":float(x.get("seller_score",0) or 0)} for x in r.json()]

def score(q, x, target, buy_pct, sell_pct):
    pq=parse_query(q); t=norm(x["title"]); s=0
    if pq["number"] and pq["number"] in t:s+=30
    if pq["name"] and pq["name"] in t:s+=30
    if pq["lang"] and pq["lang"].lower() in t:s+=10
    if pq["grade"] and pq["grade"].lower() in t:s+=10
    if pq["condition"] and pq["condition"].lower() in t:s+=5
    cost=x["price"]+x["shipping"]+x["price"]*buy_pct/100
    net=target-target*sell_pct/100
    roi=((net-cost)/cost*100) if cost else -100
    s+=max(0,min(15,(roi+30)/4))
    return round(max(0,min(100,s)),1),cost,net-cost

def fp(x):
    return hashlib.sha256((norm(x["title"])+"|"+str(round(x["price"],2))+"|"+x["marketplace"]).encode()).hexdigest()

def scan(q,max_buy,target,min_profit,buy_pct,sell_pct):
    rows=ebay(q)+generic(q)
    good=[]
    for x in rows:
        if x["price"]+x["shipping"]>max_buy:continue
        sc,cost,p=score(q,x,target,buy_pct,sell_pct)
        if p>=min_profit:
            x.update(score=sc,cost=cost,profit=p);good.append(x)
    good.sort(key=lambda x:x["score"],reverse=True)
    c=conn(); cur=c.execute("INSERT INTO searches(query,created_at) VALUES(?,?)",(q,datetime.now().isoformat()))
    sid=cur.lastrowid
    for x in good:
        try:c.execute("""INSERT INTO listings(fp,search_id,marketplace,title,price,shipping,url,currency,condition,seller_score,fetched_at)
          VALUES(?,?,?,?,?,?,?,?,?,?,?)""",(fp(x),sid,x["marketplace"],x["title"],x["price"],x["shipping"],x["url"],x["currency"],x["condition"],x["seller_score"],datetime.now().isoformat()))
        except sqlite3.IntegrityError:pass
    c.commit();c.close();return good

def notify(x):
    msg=f"🔥 {x['title']}\nAchat: {x['cost']:.2f} €\nBénéfice: {x['profit']:.2f} €\nScore: {x['score']}/100\n{x['url']}"
    tok,chat=os.getenv("TELEGRAM_BOT_TOKEN"),os.getenv("TELEGRAM_CHAT_ID")
    if tok and chat: requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",data={"chat_id":chat,"text":msg},timeout=15)
    wh=os.getenv("DISCORD_WEBHOOK_URL")
    if wh: requests.post(wh,json={"content":msg},timeout=15)

st.set_page_config(page_title="PokéResell V3",page_icon="🃏",layout="wide")
st.title("🃏 PokéResell Bot V3")
st.caption("Identification • comparaison • rentabilité • alertes")

with st.sidebar:
    st.header("Frais")
    buy_pct=st.number_input("Frais achat %",0.,50.,0.,.1)
    sell_pct=st.number_input("Frais revente %",0.,50.,10.,.1)
q=st.text_input("Recherche Pokémon / carte",placeholder="Pikachu 199/165 151 FR PSA 10")
a,b,c=st.columns(3)
with a:max_buy=st.number_input("Budget max",0.,100000.,100.,1.)
with b:target=st.number_input("Revente visée",0.,100000.,150.,1.)
with c:min_profit=st.number_input("Bénéfice minimum",0.,100000.,20.,1.)

if q:
    st.write("**Carte comprise par le moteur :**",parse_query(q))

if st.button("🚀 Rechercher",type="primary"):
    if q:
        try:st.session_state.res=scan(q,max_buy,target,min_profit,buy_pct,sell_pct)
        except Exception as e:st.error(str(e))
res=st.session_state.get("res",[])
if res:
    table=[{"Score":x["score"],"Plateforme":x["marketplace"],"Carte":x["title"],
            "Achat":round(x["price"],2),"Port":round(x["shipping"],2),
            "Coût":round(x["cost"],2),"Revente":target,"Bénéfice":round(x["profit"],2),"Lien":x["url"]} for x in res]
    st.dataframe(table,use_container_width=True,hide_index=True,column_config={"Lien":st.column_config.LinkColumn("Annonce")})
    notify_top=st.checkbox("Envoyer le meilleur résultat à Telegram/Discord")
    if notify_top and res: notify(res[0])
    st.success(f"🥇 Meilleure opportunité : {res[0]['score']}/100 — {res[0]['profit']:.2f} €")
else: st.info("Configure eBay puis lance une recherche.")

st.divider()
st.subheader("⚠️ Fiabilité")
st.write("Le moteur classe les annonces mais ne garantit ni l'authenticité, ni l'état réel, ni le prix futur de revente. Vérifie toujours l'annonce avant achat.")
