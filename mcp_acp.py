"""Porte MCP de l'ACP, en lecture seule : un seul outil, « chercher_passages », qui rend des passages de livres avec chapitre et page.

    python acp_tokens.py mcp --note "Imprimatur"         # affiche un jeton, une seule fois
    claude mcp add --transport http acp http://127.0.0.1:5087/mcp --header "Authorization: Bearer <jeton>"

Servie par web_acp.py sur /mcp, à cette machine seulement (ACP_MCP_HOTES) : le tunnel public ne l'ouvre pas. Aucun modèle de langue : la question
reste sur le P620, et elle n'est écrite nulle part. ponytail: révisions MCP « à initialize » (2025), sans session ni flux ; les logiciels plus récents y reviennent d'eux-mêmes.
"""
import json, os, time
from collections import Counter

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
HOTES = set(os.environ.get("ACP_MCP_HOTES", "127.0.0.1 localhost").split())
PAR_JOUR = 500                                        # par jeton : de quoi relire une thèse, pas de quoi aspirer les livres. ponytail: compté en mémoire, un redémarrage remet à zéro
COMPTE = Counter()
OUTIL = {
    "name": "chercher_passages", "title": "Chercher dans les livres d'anatomie pathologique",
    "description": "Passages de livres (« livre ») et de cours (« cours », preuve inférieure) d'anatomie pathologique adulte les plus proches d'une phrase ou d'une question, en français ou en anglais, avec source, chapitre et page. "
                   "Un passage proche n'est pas une preuve : à lire dans la source. Aucune donnée de patient dans la question.",
    "inputSchema": {"type": "object", "required": ["question"], "additionalProperties": False, "properties": {
        "question": {"type": "string", "minLength": 8, "maxLength": 2000, "description": "La phrase ou la question"},
        "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5, "description": "Nombre de passages"}}},
    "outputSchema": {"type": "object", "required": ["passages"], "properties": {"passages": {"type": "array", "items": {
        "type": "object", "required": ["source", "preuve", "texte"], "properties": {x: {"type": "string"} for x in ("source", "chapitre", "page", "preuve", "texte", "lien", "licence")}}}}},
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}


def passages(question, k):
    import recherche, sqlite3
    out = recherche.search(question, k=k)[2]
    con = sqlite3.connect(f"file:{recherche.ROOT / 'anapath_rag.db'}?mode=ro", uri=True)
    try: info = {s: (e, a) for s, e, a in con.execute("SELECT source_short, edition, annee FROM source_info")}
    finally: con.close()
    L = []
    for st, _, src, ch, pl, txt in out:
        ed, an = info.get(src, (None, None)); x = {"source": ", ".join(str(v) for v in (src.replace("_", " "), ed, an) if v), "chapitre": ch, "page": pl and str(pl), "preuve": "livre" if st == "book" else "cours", "texte": " ".join(txt.split())}
        if src == "librepathology": x |= {"lien": "https://librepathology.org/wiki/" + (ch or "").replace(" ", "_"), "licence": "CC BY-NC-SA 4.0"}
        L.append({c: v for c, v in x.items() if v})
    return L


def appeler(p, qui, chercher):
    """Le résultat de l'outil ; une erreur d'usage se dit dans le résultat, lisible par qui appelle."""
    rate = lambda t: {"content": [{"type": "text", "text": t}], "isError": True}
    a = p.get("arguments") if isinstance(p.get("arguments"), dict) else {}; q, k = a.get("question"), a.get("k", 5)
    if not isinstance(q, str) or not 8 <= len(q.strip()) <= 2000: return rate("« question » : une phrase de 8 à 2000 signes.")
    if type(k) is not int or not 1 <= k <= 10: return rate("« k » : un nombre de 1 à 10.")
    jour = (time.strftime("%F"), qui)
    if COMPTE[jour] >= PAR_JOUR: return rate(f"Plafond de {PAR_JOUR} recherches par jour atteint pour ce jeton.")
    COMPTE[jour] += 1
    try: r = {"passages": chercher(q.strip(), k)}
    except Exception as e: print("mcp : recherche en échec,", type(e).__name__, flush=True); return rate("La recherche n'a pas abouti. Réessaie dans une minute.")
    return {"content": [{"type": "text", "text": json.dumps(r, ensure_ascii=False)}], "structuredContent": r, "isError": False}


def traiter(m, qui, chercher):
    """(statut HTTP, réponse JSON-RPC ou None)."""
    dire = lambda **k: (200, {"jsonrpc": "2.0", "id": m["id"]} | k)
    if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str): return 400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Requête JSON-RPC attendue"}}
    if "id" not in m: return 202, None                 # une notification
    p = m.get("params") if isinstance(m.get("params"), dict) else {}
    match m["method"]:
        case "initialize": return dire(result={"protocolVersion": p.get("protocolVersion") if p.get("protocolVersion") in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}}, "serverInfo": {"name": "anapath-acp", "version": "1"}, "instructions": OUTIL["description"]})
        case "ping": return dire(result={})
        case "tools/list": return dire(result={"tools": [OUTIL]})
        case "tools/call" if p.get("name") == OUTIL["name"]: return dire(result=appeler(p, qui, chercher))
        case "tools/call": return dire(error={"code": -32602, "message": "Outil inconnu"})
    return dire(error={"code": -32601, "message": "Méthode inconnue"})


def repondre(req, verrou, chercher=passages):
    """La réponse Flask à une requête sur /mcp."""
    from flask import Response, jsonify
    import acp_tokens
    if req.host.rpartition(":")[0] not in HOTES and req.host not in HOTES or "Cf-Ray" in req.headers: return Response(status=404)      # par le tunnel : cette porte n'existe pas
    if req.headers.get("Origin"): return Response(status=403)                                                                          # une page web n'a rien à faire ici
    if req.method != "POST": return Response(status=405, headers={"Allow": "POST"})
    qui = acp_tokens.reconnaitre(req.headers.get("Authorization", "").removeprefix("Bearer ").strip())
    if not qui: time.sleep(.5); return Response(status=401, headers={"WWW-Authenticate": "Bearer"})
    if (v := req.headers.get("MCP-Protocol-Version")) and v not in VERSIONS + ("2024-11-05",): return jsonify({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": f"Version de MCP non prise en charge ; ici : {', '.join(VERSIONS)}"}}), 400
    if (req.content_length or 0) > 100_000: return Response(status=413)
    def un(q, k):
        with verrou: return chercher(q, k)             # une recherche à la fois, comme les pages
    statut, r = traiter(req.get_json(silent=True, force=True), qui, un)
    return (jsonify(r), statut) if r else Response(status=statut)
