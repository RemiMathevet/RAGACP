"""python test_mcp.py — la porte MCP, avec une recherche fabriquée et une base de jetons provisoire. Ni modèle, ni livres."""
import json, secrets, sys, tempfile, threading
from pathlib import Path
from flask import Flask, request
import acp_tokens, mcp_acp as M

acp_tokens.DB = Path(tempfile.mkdtemp()) / "t.db"
def jeton(genre):
    j = secrets.token_urlsafe(32); c = acp_tokens.con(); c.execute("INSERT INTO jetons (hachage, genre) VALUES (?,?)", (acp_tokens.hacher(j), genre)); c.commit(); return j
J, DL = jeton("mcp"), jeton("dl"); vu = []
def cherche(q, k):
    vu.append((q, k))
    if "panne" in q: raise RuntimeError("chemin secret /media/x")
    return [{"source": "livre", "preuve": "livre", "texte": "Un passage.", "page": "12"}] * k
app = Flask(__name__); app.add_url_rule("/mcp", "mcp", lambda: M.repondre(request, threading.Lock(), cherche), methods=["GET", "POST", "DELETE"])

if __name__ == "__main__" and "servir" in sys.argv:       # pour essayer avec un vrai logiciel MCP
    print(J, flush=True); app.run("127.0.0.1", int(sys.argv[-1]), threaded=True)
elif __name__ == "__main__":
    k = app.test_client()
    def dit(m, statut=200, j=J, base="http://127.0.0.1:5087", **h):
        r = k.post("/mcp", data=m if isinstance(m, str) else json.dumps(m), base_url=base, headers={"Authorization": f"Bearer {j}"} | h); assert r.status_code == statut, (m, r.status_code, r.data[:200]); return r.get_json(silent=True)
    rq = lambda methode, **p: {"jsonrpc": "2.0", "id": 7, "method": methode, "params": p}; outil = lambda **a: dit(rq("tools/call", name="chercher_passages", arguments=a))["result"]
    # la porte : sans jeton, mauvais jeton, jeton de téléchargement, tunnel, page web, autre méthode
    for j in ("", "x" * 43, DL): dit(rq("ping"), 401, j)
    dit(rq("ping"), 404, base="https://acp.exemple.org"); dit(rq("ping"), 404, **{"Cf-Ray": "x"}); dit(rq("ping"), 403, Origin="http://127.0.0.1:5087"); assert k.get("/mcp", base_url="http://localhost:5087").status_code == 405
    assert not vu
    # le protocole
    assert dit(rq("initialize", protocolVersion="2025-06-18"))["result"]["protocolVersion"] == "2025-06-18" and dit(rq("initialize", protocolVersion="2030-01-01"))["result"]["protocolVersion"] == M.VERSIONS[0]
    dit({"jsonrpc": "2.0", "method": "notifications/initialized"}, 202); dit("pas du json", 400); dit([1], 400); dit(rq("ping"), 400, **{"MCP-Protocol-Version": "2030-01-01"}); assert dit(rq("ping"))["result"] == {} and dit(rq("resources/list"))["error"]["code"] == -32601
    assert [t["name"] for t in dit(rq("tools/list"))["result"]["tools"]] == ["chercher_passages"] and dit(rq("tools/call", name="autre"))["error"]["code"] == -32602
    # l'outil
    r = outil(question="  une phrase à vérifier  ", k=2); assert len(r["structuredContent"]["passages"]) == 2 and json.loads(r["content"][0]["text"]) == r["structuredContent"] and vu == [("une phrase à vérifier", 2)]
    for a in ({}, dict(question="court"), dict(question="x" * 2001), dict(question=3), dict(question="une phrase longue", k=11), dict(question="une phrase longue", k=True), dict(question="une phrase longue", k="2")): assert outil(**a)["isError"], a
    assert len(vu) == 1; r = outil(question="une panne à venir"); assert r["isError"] and "secret" not in r["content"][0]["text"]
    M.PAR_JOUR = 4; assert not outil(question="une phrase longue")["isError"] and not outil(question="une phrase longue")["isError"] and "Plafond" in outil(question="une phrase longue")["content"][0]["text"]
    acp_tokens.con().execute("UPDATE jetons SET revoque=1").connection.commit(); dit(rq("ping"), 401); print("OK")
