import json, urllib.request, urllib.error, time
B="https://api.tfl.gov.uk"
def get(p, **h):
    t=time.time()
    try:
        r=urllib.request.urlopen(urllib.request.Request(B+p,headers={"user-agent":"bus-stops-builder/1.0","accept":"application/json",**h}),timeout=60); b=r.read(); s=r.status; H=r.headers
    except urllib.error.HTTPError as e: b=e.read(); s=e.code; H=e.headers
    print("##",p,h,s,len(b),round(time.time()-t,1),{k:v for k,v in H.items() if "imit" in k or "etry" in k or "ache" in k})
    try: return json.loads(b)
    except Exception: print(b[:300]); return None
print(get("/Line/Meta/Modes?app_key=notarealkey"))
x=get("/Line/Meta/Modes",app_key="notarealkey"); print(str(x)[:200])
L=get("/Line/Mode/bus/Route?serviceTypes=Regular,Night")
print(len(L), sum(len(l["routeSections"]) for l in L), [l["id"] for l in L][::12], [l["id"] for l in L if l["id"].startswith("n")][:60])
import collections
print(collections.Counter((s["direction"],s["serviceType"]) for l in L for s in l["routeSections"]))
for p in ("/Line/24/Route/Sequence/all","/Line/24/Route/Sequence/outbound","/Line/24/Route/Sequence/inbound","/Line/n8/Route/Sequence/outbound","/Line/n8/Route/Sequence/outbound?serviceTypes=Regular,Night","/Line/1/Route/Sequence/inbound?excludeCrowding=true"):
    r=get(p)
    if not r or "orderedLineRoutes" not in r: print(str(r)[:300]); continue
    print(list(r)); print([(o["name"],o["serviceType"],len(o["naptanIds"]),o["naptanIds"][:2],o["naptanIds"][-1]) for o in r["orderedLineRoutes"]])
    print([(q["branchId"],q["direction"],q["nextBranchIds"],q.get("serviceType"),len(q["stopPoint"])) for q in r["stopPointSequences"]], json.dumps(r["stopPointSequences"][0]["stopPoint"][0])[:900])
r=get("/StopPoint/490008660N/Arrivals"); print(json.dumps(r)[:1500])
for i in range(70):
    r=get(f"/Line/{L[i]['id']}/Route/Sequence/outbound")
    if r and "stopPointSequences" not in r: print(str(r)[:300]); break
