#!/usr/bin/env python3
"""
Laboratório de CEP (Complex Event Processing) para Zabbix 8.0.

O setup cria, via API, em qualquer Zabbix 8.0:
  - grupo e host do lab, com 7 itens trapper e as triggers;
  - 7 regras CEP que demonstram os 5 tipos de janela;
  - scripts no menu do host ("Webinar CEP") que disparam cada lab com zabbix_sender.

O zabbix_sender precisa estar instalado onde os scripts executam (veja o README).

Uso:
    export ZABBIX_URL=https://meu-zabbix.exemplo.com
    export ZABBIX_TOKEN=<token de API>
    python3 cep_lab.py setup       # cria tudo
    python3 cep_lab.py commands    # mostra os comandos zabbix_sender de cada lab
    python3 cep_lab.py reset       # fecha os problemas do lab e zera as janelas das regras
    python3 cep_lab.py teardown    # remove tudo o que o setup criou

Só usa a biblioteca padrão do Python 3.8+.
Labs adaptados do workshop de CEP de Kaspars Mednis (Zabbix Summit 2026).
"""
import argparse
import json
import os
import shlex
import ssl
import sys
import time
import urllib.error
import urllib.request


class Api:
    def __init__(self, url, token, insecure=False):
        url = url.rstrip("/")
        self.url = url if url.endswith("api_jsonrpc.php") else url + "/api_jsonrpc.php"
        self.token = token
        self.ctx = ssl._create_unverified_context() if insecure else None

    def call(self, method, params, auth=True, fatal=True):
        hdr = {"Content-Type": "application/json-rpc"}
        if auth:
            hdr["Authorization"] = "Bearer " + self.token
        body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url, body, hdr),
                                        context=self.ctx, timeout=30) as r:
                res = json.load(r)
        except (urllib.error.URLError, ConnectionError, ValueError) as e:
            if not fatal:
                raise RuntimeError(str(e))
            sys.exit(f"Erro ao acessar {self.url}: {e}")
        if "error" in res:
            e = res["error"]
            msg = f"{method}: {e.get('message')} {e.get('data', '')}"
            if not fatal:
                raise RuntimeError(msg)
            sys.exit(msg)
        return res["result"]

    def login(self, user, password, wait=0):
        """Autentica com usuário e senha; com wait > 0, tenta até a API e o banco ficarem prontos."""
        deadline = time.time() + wait
        while True:
            try:
                self.call("apiinfo.version", [], auth=False, fatal=False)
                self.token = self.call("user.login", {"username": user, "password": password},
                                       auth=False, fatal=False)
                return
            except RuntimeError as e:
                if time.time() >= deadline:
                    sys.exit(f"Não consegui autenticar em {self.url}: {e}")
                print(f"aguardando o Zabbix ficar pronto... ({str(e)[:80]})", flush=True)
                time.sleep(5)


# ---------------------------------------------------------------- definição do lab

ITEMS = [  # chave, nome do problema, tags, geração múltipla de eventos
    ("app",    "Aplicação indisponível",     {"service": "customer-portal"}, 0),
    ("disk",   "Latência de disco alta",     {"service": "storage"}, 0),
    ("route",  "Checkout indisponível",      {"service": "checkout"}, 0),
    ("uplink", "Uplink da filial caiu",      {"service": "branch-network"}, 0),
    ("ping",   "Host da filial inacessível", {"service": "branch-network"}, 0),
    ("web",    "Falha na checagem HTTP",     {"service": "branch-network"}, 0),
    ("login",  "Falha de login",             {"service": "authentication", "event": "login_failed"}, 1),
]

# scripts do menu: nome e sequência de envios (chave, valor); "sleep" = pausa de 1 s
SCRIPTS = [
    ("1 · Aplicação cai",                 [("app", 1)]),
    ("2 · Latência de disco",             [("disk", 1)]),
    ("3 · Checkout cai",                  [("route", 1)]),
    ("4a · Uplink da filial cai (causa)", [("uplink", 1)]),
    ("4b · Sintomas: ping + HTTP",        [("ping", 1), "sleep", ("web", 1)]),
    ("5 · Três falhas de login",          [("login", 1), ("login", 1), ("login", 1)]),
    ("5 · Mais uma falha de login",       [("login", 1)]),
    ("9 · Resolver tudo",                 [(k, 0) for k, *_ in ITEMS]),
]

F0 = {"evaltype": 0, "conditions": []}
OPEN, COPIED, SUPP = 30, 34, 35          # condições de operação: aberto, clonado, suprimido
PATTERN = """var events = cep_get_events();
var failures = 0;
for (var i = 0; i < events.length; i++) {
    if (!events[i].is_copied)
        failures++;
}
return failures >= 3 ? 'true' : 'false';"""


def rules(host, prefix):
    def flt(service, extra=()):
        c = [{"type": 36, "operator": 0, "host_name": host},
             {"type": 26, "operator": 0, "tag": "service", "tag_value": service}]
        c += [{"type": 26, "operator": 0, "tag": t, "tag_value": v} for t, v in extra]
        return {"evaltype": 1, "conditions": c}

    def cond(*pairs):
        return {"evaltype": 1, "conditions": [{"type": t, "operator": 10 if y else 11} for t, y in pairs]}

    def win(d, **kw):
        return dict({"duration": d, "capacity": 0, "group_by_host": 1, "group_by_host_group": 0,
                     "group_by_tags": 0}, **kw)

    return [
        {"name": f"{prefix} 1 · Dono da aplicação", "sortorder": 10, "window_type": 0,
         "filter": flt("customer-portal"),
         "description": "None: o problema já nasce com o time responsável.",
         "operations": [{"sortorder": 1, "execute_when": 0, "type": 11, "tag": "team",
                         "tag_value": "applications", "filter": F0}]},
        {"name": f"{prefix} 2 · Fecha problema antigo de storage", "sortorder": 20, "window_type": 1,
         "filter": flt("storage"), "window": win("1m"),
         "description": "Simple (multiple): quando o evento expira da janela e ainda está aberto, marca e fecha.",
         "operations": [
             {"sortorder": 1, "execute_when": 2, "type": 11, "tag": "closed_by", "tag_value": "cep",
              "filter": cond((OPEN, 1))},
             {"sortorder": 2, "execute_when": 2, "type": 2, "filter": cond((OPEN, 1))}]},
        {"name": f"{prefix} 2 · Time de storage", "sortorder": 21, "window_type": 1,
         "filter": flt("storage"), "window": win("1m"),
         "description": "Simple (multiple): o mesmo evento entra também nesta janela e ganha o time.",
         "operations": [{"sortorder": 1, "execute_when": 1, "type": 11, "tag": "team",
                         "tag_value": "storage", "filter": F0}]},
        {"name": f"{prefix} 3 · Pagamentos", "sortorder": 30, "window_type": 3,
         "filter": flt("checkout"), "window": win("1m"),
         "description": "Simple (once): a primeira regra que casa fica com o evento.",
         "operations": [{"sortorder": 1, "execute_when": 1, "type": 11, "tag": "team",
                         "tag_value": "payments", "filter": F0}]},
        {"name": f"{prefix} 3 · Fallback NOC", "sortorder": 31, "window_type": 3,
         "filter": flt("checkout"), "window": win("1m"),
         "description": "Simple (once): casa o mesmo filtro, mas o evento já foi consumido pela regra anterior.",
         "operations": [{"sortorder": 1, "execute_when": 1, "type": 11, "tag": "team",
                         "tag_value": "noc", "filter": F0}]},
        {"name": f"{prefix} 4 · Incidente de rede da filial", "sortorder": 40, "window_type": 2,
         "filter": flt("branch-network"), "window": win("2m", event_count_tag="symptom_count"),
         "description": "Cause and symptoms: o primeiro evento vira causa e conta os sintomas que chegam depois.",
         "operations": [{"sortorder": 1, "execute_when": 1, "type": 11, "tag": "incident",
                         "tag_value": "network", "filter": F0}]},
        {"name": f"{prefix} 5 · Falhas de login repetidas", "sortorder": 50, "window_type": 4,
         "filter": flt("authentication", [("event", "login_failed")]), "window": win("1m", script=PATTERN),
         "description": "Pattern match: 3 falhas originais na janela geram 1 incidente clonado e suprimem o ruído.",
         "operations": [
             {"sortorder": 1, "execute_when": 0, "type": 1, "event_name": "Falhas de login repetidas",
              "filter": cond((COPIED, 1))},
             {"sortorder": 2, "execute_when": 4, "type": 9, "scope": 2, "filter": F0,
              "scope_filter": cond((COPIED, 0), (OPEN, 1), (SUPP, 0))},
             {"sortorder": 3, "execute_when": 4, "type": 7, "suppress_duration": "0", "scope": 2, "filter": F0,
              "scope_filter": cond((COPIED, 0), (OPEN, 1), (SUPP, 0))}]},
    ]


def sender_cmd(a, steps):
    base = f"{a.sender} -z {shlex.quote(a.server)} -p {a.port} -s {shlex.quote(a.host)}"
    return " && ".join("sleep 1" if st == "sleep" else f"{base} -k cep.{st[0]} -o {st[1]}" for st in steps)


# ---------------------------------------------------------------- comandos

def get_host(api, host):
    h = api.call("host.get", {"filter": {"host": host}, "output": ["hostid"]})
    return h[0]["hostid"] if h else None


def lab_rules(api, prefix):
    return [r for r in api.call("cepRule.get", {"output": ["cep_ruleid", "name"]})
            if r["name"].startswith(prefix + " ")]


def lab_scripts(api, menu):
    return api.call("script.get", {"output": ["scriptid", "name"], "filter": {"menu_path": menu}})


def setup(api, a):
    ver = api.call("apiinfo.version", [], auth=False)
    if int(ver.split(".")[0]) < 8:
        sys.exit(f"Este lab precisa do Zabbix 8.0 ou superior (encontrado {ver}).")
    print(f"Zabbix {ver} em {api.url}")

    g = api.call("hostgroup.get", {"filter": {"name": a.group}, "output": ["groupid"]})
    gid = g[0]["groupid"] if g else api.call("hostgroup.create", {"name": a.group})["groupids"][0]

    hid = get_host(api, a.host)
    if not hid:
        h = {"host": a.host, "groups": [{"groupid": gid}], "tags": [{"tag": "lab", "value": "cep"}]}
        if a.agent:
            h["interfaces"] = [{"type": 1, "main": 1, "useip": 1, "ip": a.agent, "dns": "", "port": "10050"}]
        hid = api.call("host.create", h)["hostids"][0]
        print(f"host '{a.host}' criado")

    have = {i["key_"] for i in api.call("item.get", {"hostids": hid, "output": ["key_"]})}
    for k, name, tags, mult in ITEMS:
        key = f"cep.{k}"
        if key in have:
            continue
        api.call("item.create", {"hostid": hid, "name": f"CEP lab: {k}", "key_": key, "type": 2,
                                 "value_type": 3, "tags": [{"tag": "component", "value": "cep-lab"}]})
        api.call("trigger.create", {"description": name, "expression": f"last(/{a.host}/{key})=1",
                                    "priority": 2, "type": mult, "manual_close": 1,
                                    "tags": [{"tag": t, "value": v} for t, v in tags.items()]})
        print(f"item + trigger {key}")

    exist = {r["name"]: r["cep_ruleid"] for r in lab_rules(api, a.prefix)}
    for r in rules(a.host, a.prefix):
        r.update(stop=0, status=0)
        if r["name"] in exist:
            r["cep_ruleid"] = exist[r["name"]]
            api.call("cepRule.update", [r])
            print(f"regra atualizada: {r['name']}")
        else:
            api.call("cepRule.create", [r])
            print(f"regra criada:     {r['name']}")

    have_s = {s["name"]: s["scriptid"] for s in lab_scripts(api, a.menu)}
    for name, steps in SCRIPTS:
        sc = {"name": name, "menu_path": a.menu, "type": 0, "execute_on": 0 if a.agent else 1,
              "scope": 2, "groupid": gid, "host_access": 2, "command": sender_cmd(a, steps)}
        try:
            if name in have_s:
                sc["scriptid"] = have_s[name]
                api.call("script.update", sc, fatal=False)
            else:
                api.call("script.create", sc, fatal=False)
        except RuntimeError as e:
            if "disabled by server configuration" in str(e):
                print("\nATENÇÃO: o server está com EnableGlobalScripts=0 e recusou scripts executados nele.")
                print("Opções: 1) EnableGlobalScripts=1 no zabbix_server.conf + restart e rode o setup de novo;")
                print("        2) rode o setup com --agent <IP de um agent com zabbix_sender e system.run liberado>;")
                print("        3) dispare os labs na mão: python3 cep_lab.py commands")
                return
            sys.exit(str(e))
        print(f"script {a.menu} → {name}")

    if a.module:
        m = api.call("module.get", {"output": ["moduleid", "status"], "filter": {"id": a.module}})
        if not m:
            api.call("module.create", {"id": a.module, "relative_path": f"modules/{a.module}", "status": 1})
        elif m[0]["status"] != "1":
            api.call("module.update", {"moduleid": m[0]["moduleid"], "status": 1})
        print(f"módulo {a.module} habilitado")

    print(f"\nPronto. Em Monitoring → Problems (ou Hosts), clique no host {a.host} → {a.menu}.")
    print("As regras CEP chegam ao server em até 1 min (ou: zabbix_server -R config_cache_reload).")
    if a.agent:
        print(f"Os scripts executam no agent {a.agent}: ele precisa do zabbix_sender e de AllowKey=system.run[*].")
    else:
        print("Os scripts executam no Zabbix server: ele precisa do zabbix_sender e de EnableGlobalScripts=1.")


def reset(api, a):
    hid = get_host(api, a.host)
    if not hid:
        sys.exit(f"Host '{a.host}' não existe.")
    left = api.call("problem.get", {"hostids": hid, "output": ["eventid"]})
    if left:
        api.call("event.acknowledge", {"eventids": [p["eventid"] for p in left], "action": 1})
    for r in lab_rules(api, a.prefix):
        api.call("cepRule.resettimewindows", {"cep_ruleid": r["cep_ruleid"]})
    print(f"reset: {len(left)} problema(s) fechado(s), janelas das regras zeradas.")
    print("Rode também '9 · Resolver tudo' para voltar os itens a 0 antes de repetir os labs.")


def teardown(api, a):
    ids = [r["cep_ruleid"] for r in lab_rules(api, a.prefix)]
    if ids:
        api.call("cepRule.delete", ids)
    sids = [s["scriptid"] for s in lab_scripts(api, a.menu)]
    if sids:
        api.call("script.delete", sids)
    hid = get_host(api, a.host)
    if hid:
        api.call("host.delete", [hid])
    g = api.call("hostgroup.get", {"filter": {"name": a.group}, "output": ["groupid"], "selectHosts": "count"})
    if g and int(g[0]["hosts"]) == 0:
        api.call("hostgroup.delete", [g[0]["groupid"]])
    print(f"teardown: {len(ids)} regra(s), {len(sids)} script(s), host '{a.host}' e grupo vazio removidos.")


def commands(a):
    for name, steps in SCRIPTS:
        print(f"# {name}\n{sender_cmd(a, steps)}\n")


def main():
    p = argparse.ArgumentParser(description="Laboratório de CEP para Zabbix 8.0")
    p.add_argument("command", choices=["setup", "commands", "reset", "teardown"])
    p.add_argument("--url", default=os.environ.get("ZABBIX_URL"), help="URL do frontend (ou ZABBIX_URL)")
    p.add_argument("--token", default=os.environ.get("ZABBIX_TOKEN"), help="token de API (ou ZABBIX_TOKEN)")
    p.add_argument("--host", default="workshop", help="host do lab (padrão: workshop)")
    p.add_argument("--group", default="Webinar CEP", help="grupo do host e dos scripts (padrão: Webinar CEP)")
    p.add_argument("--prefix", default="CEP Lab", help="prefixo do nome das regras CEP (padrão: CEP Lab)")
    p.add_argument("--menu", default="Webinar CEP", help="pasta dos scripts no menu do host (padrão: Webinar CEP)")
    p.add_argument("--agent", metavar="IP",
                   help="executar os scripts no agent deste IP (cria a interface) em vez de no server")
    p.add_argument("--server", default="127.0.0.1",
                   help="Zabbix server ou proxy que recebe o zabbix_sender (padrão: 127.0.0.1)")
    p.add_argument("--port", default="10051", help="porta do trapper (padrão: 10051)")
    p.add_argument("--sender", default="zabbix_sender", help="caminho do zabbix_sender (padrão: zabbix_sender)")
    p.add_argument("--module", metavar="ID",
                   help="habilitar um módulo de frontend já copiado para modules/ID (ex.: cep-window-inspector)")
    p.add_argument("--user", default=os.environ.get("ZABBIX_USER"),
                   help="usuário, se não usar token (ou ZABBIX_USER)")
    p.add_argument("--password", default=os.environ.get("ZABBIX_PASSWORD"),
                   help="senha, se não usar token (ou ZABBIX_PASSWORD)")
    p.add_argument("--wait", type=int, default=0, metavar="SEG",
                   help="esperar até SEG segundos o Zabbix ficar pronto (útil em containers)")
    p.add_argument("--insecure", action="store_true", help="não validar o certificado TLS")
    a = p.parse_args()
    if a.command == "commands":
        return commands(a)
    if not a.url or not (a.token or (a.user and a.password)):
        p.error("informe --url e --token (ou --user e --password)")
    api = Api(a.url, a.token, a.insecure)
    if not a.token:
        api.login(a.user, a.password, a.wait)
    {"setup": setup, "reset": reset, "teardown": teardown}[a.command](api, a)


if __name__ == "__main__":
    main()



