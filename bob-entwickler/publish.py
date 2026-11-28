"""Reviewed documentation PRs; never updates main, runs code, or merges."""
import base64
import hashlib
import re
from urllib.parse import quote
from urllib.error import HTTPError

def eligible(path):
    return isinstance(path,str) and (
        path == "README.md" or
        (re.fullmatch(r"(?:docs|bob-entwickler)/[A-Za-z0-9_/-]+\.md",path)
         and all(part not in ("",".","..") for part in path.split("/")))
    ) and not re.search(r"secret|credential|private|keystore|token|password",path,re.I)

def publish(draft, acknowledged, git):
    if acknowledged is not True:
        raise ValueError("Bitte den konkreten Entwurf prüfen und seine öffentliche Veröffentlichung bestätigen.")
    path=draft["path"]
    if not eligible(path):
        raise ValueError("Automatische PR-Erstellung ist zunächst auf Dokumentation begrenzt. Programmcode bleibt ein lokaler Entwurf.")
    if draft["archived"]:
        raise ValueError("Archivierten Entwurf zuerst wiederherstellen.")
    ident=draft["id"]
    if not re.fullmatch(r"[0-9a-f]{32}",ident):
        raise ValueError("Ungültige Entwurfs-ID.")
    p=draft["proposal"]
    replacement=p["replacement"]
    if not isinstance(replacement,str) or not replacement.strip() or len(replacement.encode())>16000:
        raise ValueError("Ungültiger Entwurf.")
    branch="bob-entwickler/draft-"+ident
    head="ichrob:"+branch
    existing=git("/pulls?state=all&head="+quote(head,safe="")+"&base=main")
    if existing:
        pr=existing[0]
        return {"status":"existing_pr","branch":branch,"number":pr["number"],"url":pr["html_url"],"state":pr["state"]}
    base=git("/git/ref/heads/main")["object"]["sha"]
    source=git("/contents/"+quote(path,safe="/")+"?ref="+quote(base,safe=""))
    if source.get("type")!="file" or source.get("encoding")!="base64":
        raise ValueError("Ausgangsdatei nicht verfügbar.")
    raw=base64.b64decode(source["content"])
    if hashlib.sha256(raw).hexdigest()!=p["base_sha256"]:
        raise ValueError("Ausgangsversion verändert. Bitte neuen Entwurf erstellen.")
    if raw==replacement.encode():
        raise ValueError("Der Entwurf enthält keine Änderung.")
    # A fixed, independently checked branch name prevents overwriting other work.
    try:
        old=git("/git/ref/heads/"+branch)
    except HTTPError as exc:
        if exc.code!=404:
            raise
        old=None
    if old:
        # A previous run may have made the branch but failed to create the PR.
        commit=git("/git/commits/"+old["object"]["sha"])
        compare=git("/compare/"+base+"..."+old["object"]["sha"])
        files=compare.get("files",[])
        current=git("/contents/"+quote(path,safe="/")+"?ref="+quote(old["object"]["sha"],safe=""))
        if ([x.get("sha") for x in commit.get("parents",[])]!=[base]
            or len(files)!=1 or files[0].get("filename")!=path
            or base64.b64decode(current["content"])!=replacement.encode()):
            raise ValueError("Vorhandener Entwicklungszweig stimmt nicht mit diesem Entwurf überein. Keine Änderung vorgenommen.")
    else:
        tree_base=git("/git/commits/"+base)["tree"]["sha"]
        blob=git("/git/blobs",{"content":base64.b64encode(replacement.encode()).decode(),"encoding":"base64"})["sha"]
        tree=git("/git/trees",{"base_tree":tree_base,"tree":[{"path":path,"mode":"100644","type":"blob","sha":blob}]})["sha"]
        commit=git("/git/commits",{"message":"Bob Entwickler: reviewed documentation draft "+ident[:12],"tree":tree,"parents":[base]})["sha"]
        # Create-only, no update or force push. A concurrent run cannot overwrite.
        git("/git/refs",{"ref":"refs/heads/"+branch,"sha":commit})
    pr=git("/pulls",{"title":"Bob Entwickler: Dokumentationsentwurf "+ident[:12],
                    "head":branch,"base":"main","draft":True,
                    "body":"Geprüfter lokaler Dokumentationsentwurf. Datei: "+path+
                    "\nAusgangsstand: "+base+"\nKeine automatische Zusammenführung. CI und Review separat prüfen."})
    return {"status":"draft_pr_created","branch":branch,"number":pr["number"],"url":pr["html_url"],"state":pr["state"]}
