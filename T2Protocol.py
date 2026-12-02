import json
import logging
import math
import random

from gradysim.protocol.interface import IProtocol
from gradysim.protocol.messages.telemetry import Telemetry
from gradysim.protocol.messages.communication import BroadcastMessageCommand, SendMessageCommand
from gradysim.protocol.messages.mobility import GotoCoordsMobilityCommand, SetSpeedMobilityCommand
from gradysim.simulator.extension.visualization_controller import VisualizationController

DURACAO = 300
ALTURA = 15
VELOCIDADE = 5
ROTACAO = 6
DOCK = 52.6
DOCK_RAIO = 30
TIMEOUT_VIZINHO = 0.4
MAX_SALTOS = 8

PSPEERS = (1, 6, 3)
TOPICOS = ("T1", "T2")
REGIOES = ("N", "E", "S", "W", "C")
INTERVALO_PS = 5
PROB_PUBLICAR = 0.5
PROB_ASSINAR = 0.3

INTERVALO_FALHA = 30
DURACAO_FALHA = 1
SEED = 2056

OFFSETS = {
    0: (0, 0),
    1: (35.7, 0),
    2: (17.85, -23.8),
    3: (0, -47.6),
    4: (-17.85, -23.8),
    5: (-35.7, 0),
    6: (-17.85, 23.8),
    7: (0, 47.6),
    8: (17.85, 23.8)
}
NUM_DRONES = 9
DOCKS = {"N": (0, DOCK, ALTURA), "E": (DOCK, 0, ALTURA), "S": (0, -DOCK, ALTURA), "W": (-DOCK, 0, ALTURA)}

pubs = {}
subs = []
entregas = {}
falhas = []
rota_usa = {}
tabelas = {}
docks = {}
recebidas = {"ok": 0, "falsos": 0}
convergencia = {}
guardadas = {}


agenda_falhas = []
rng_falhas = random.Random(SEED)
t_falha = INTERVALO_FALHA
while t_falha + DURACAO_FALHA <= DURACAO:
    agenda_falhas.append(rng_falhas.randrange(NUM_DRONES))
    t_falha += INTERVALO_FALHA


def passa_filtro(pub, filtro):
    return pub["regiao"] in filtro


class Cliente:
    def __init__(self, id, regiao):
        self.id = id
        self.regiao = regiao
        self.rng = random.Random(SEED * 1000 + id)
        self.seq = 0
        self.assinaturas = {}
        self.lidas = {"T1": set(), "T2": set()}

    def publicar(self, topico, dados, t):
        self.seq += 1
        pub = {"id": "p" + str(self.id) + "_" + str(self.seq), "topico": topico, "regiao": self.regiao,
               "autor": self.id, "seq": self.seq, "t": t, "dados": dados}
        pubs[pub["id"]] = pub
        return {"op": "publicar", "pub": pub}

    def assinar(self, t, tipo):
        tamanho = self.rng.randint(1, len(REGIOES))
        topico = self.rng.choice(TOPICOS)
        filtro = sorted(self.rng.sample(REGIOES, tamanho))
        self.assinaturas[topico] = filtro
        sub = {"assinante": self.id, "topico": topico, "filtro": filtro, "t": t, "tipo": tipo}
        subs.append(sub)
        return {"op": "assinar", "sub": sub, "lidas": list(self.lidas[topico])}

    def pedidos(self, tipo):
        lista = []
        for topico in self.assinaturas:
            lista.append({"op": "pedir", "assinante": self.id, "topico": topico, "filtro": self.assinaturas[topico],
                          "tipo": tipo, "lidas": list(self.lidas[topico])})
        return lista

    def recebe(self, pub, t):
        topico = pub["topico"]
        if pub["id"] in self.lidas[topico]:
            return False
        if topico not in self.assinaturas or not passa_filtro(pub, self.assinaturas[topico]):
            recebidas["falsos"] += 1
            return False
        recebidas["ok"] += 1
        self.lidas[topico].add(pub["id"])
        entregas[(pub["id"], self.id)] = t
        return True


class Drone(IProtocol):

    def initialize(self):
        self.id = self.provider.get_id()
        self.position = (OFFSETS[self.id][0], OFFSETS[self.id][1], ALTURA)
        self.caiu = False
        self.vis = VisualizationController(self)

        self.vizinhos = {}
        self.cache = (-1, {})
        self.pendentes = []

        self.rt_sat = {}
        self.docados = set()
        self.buffer_sat = []

        self.cliente = Cliente(self.id, "C")
        self.syncs = set()
        self.cont_sync = 0
        self.topicos = {"T1": {}, "T2": {}}
        self.assinaturas = {}
        if self.id in PSPEERS:
            tabelas[self.id] = frozenset()

        self.provider.send_mobility_command(SetSpeedMobilityCommand(VELOCIDADE))
        t = self.provider.current_time()
        self.provider.schedule_timer("girar", t + 0.05)
        self.provider.schedule_timer("beacon", t + 0.25)
        self.provider.schedule_timer("checar", t + 0.1)
        self.provider.schedule_timer("reenviar", t + 0.25)
        self.provider.schedule_timer("ps", t + INTERVALO_PS + self.id * 0.5)
        self.provider.schedule_timer("digest", t + 5 + self.id * 0.1)
        self.provider.schedule_timer("falha", t + INTERVALO_FALHA)
        self.provider.schedule_timer("pintar", t + 1)

    def enviar(self, msg, destino=None):
        if self.caiu:
            return
        if destino is None:
            self.provider.send_communication_command(BroadcastMessageCommand(json.dumps(msg)))
        else:
            self.provider.send_communication_command(SendMessageCommand(json.dumps(msg), destino))

    def girar(self):
        ang = math.radians(ROTACAO * self.provider.current_time())
        ox, oy = OFFSETS[self.id]
        x = ox * math.cos(ang) - oy * math.sin(ang)
        y = ox * math.sin(ang) + oy * math.cos(ang)
        self.provider.send_mobility_command(GotoCoordsMobilityCommand(x, y, ALTURA))

    def rotas(self):
        t = self.provider.current_time()
        if self.cache[0] == t:
            return self.cache[1]
        vivos = {}
        for v in self.vizinhos:
            if t - self.vizinhos[v]["t"] <= TIMEOUT_VIZINHO:
                vivos[v] = self.vizinhos[v]
        rotas = {}
        for v in vivos:
            rotas[v] = [v]
        for v in sorted(vivos):
            for dest, caminho in vivos[v]["rotas"].items():
                dest = int(dest)
                if dest == self.id or self.id in caminho or v in caminho:
                    continue
                novo = [v] + caminho
                if len(novo) > MAX_SALTOS:
                    continue
                if dest not in rotas or len(novo) < len(rotas[dest]):
                    rotas[dest] = novo
        self.cache = (t, rotas)
        return rotas

    def pspeer_perto(self):
        if self.id in PSPEERS:
            return self.id, []
        rotas = self.rotas()
        melhor = None
        for p in PSPEERS:
            if p in rotas and (melhor is None or (len(rotas[p]), p) < (len(rotas[melhor]), melhor)):
                melhor = p
        if melhor is None:
            return None, []
        return melhor, rotas[melhor]

    def enviar_ps(self, op, dest=None, saltos=0):
        alvo = dest
        if alvo is None:
            alvo = self.pspeer_perto()[0]
        if alvo == self.id:
            self.tratar(op)
            return
        rota = None
        if alvo is not None:
            rota = self.rotas().get(alvo)
        if not rota or saltos + 1 > MAX_SALTOS:
            self.pendentes.append({"op": op, "dest": dest, "saltos": saltos,
                                   "expira": self.provider.current_time() + 3})
            return
        self.enviar({"type": "ps", "prox": rota[0], "dest": dest, "saltos": saltos + 1, "op": op}, rota[0])

    def chegou_ps(self, msg):
        if msg["dest"] == self.id or (msg["dest"] is None and self.id in PSPEERS):
            self.tratar(msg["op"])
        else:
            self.enviar_ps(msg["op"], msg["dest"], msg["saltos"])

    def multicast(self, mud):
        self.cont_sync += 1
        sid = str(self.id) + "_" + str(self.cont_sync)
        self.syncs.add(sid)
        self.enviar({"type": "sync", "sid": sid, "ttl": MAX_SALTOS, "mud": mud})

    def chegou_sync(self, msg):
        if msg["sid"] in self.syncs:
            return
        self.syncs.add(msg["sid"])
        if self.id in PSPEERS:
            self.guardar(msg["mud"])
        if msg["ttl"] > 1:
            msg["ttl"] -= 1
            self.enviar(msg)

    def guardar(self, mud):
        if mud["tipo"] == "pub":
            pub = mud["pub"]
            if pub["id"] in self.topicos[pub["topico"]]:
                return False
            self.topicos[pub["topico"]][pub["id"]] = pub
            if pub["id"] not in guardadas:
                guardadas[pub["id"]] = self.provider.current_time()
            return True
        sub = mud["sub"]
        chave = str(sub["assinante"]) + "|" + sub["topico"]
        if chave in self.assinaturas and self.assinaturas[chave]["t"] >= sub["t"]:
            return False
        self.assinaturas[chave] = sub
        c = (sub["assinante"], sub["topico"], sub["t"])
        if c not in convergencia:
            convergencia[c] = {"peers": set(), "tempo": None}
        convergencia[c]["peers"].add(self.id)
        if len(convergencia[c]["peers"]) == len(PSPEERS) and convergencia[c]["tempo"] is None:
            convergencia[c]["tempo"] = self.provider.current_time() - sub["t"]
        tabelas[self.id] = frozenset((s["assinante"], s["topico"], tuple(s["filtro"]), s["t"])
                                     for s in self.assinaturas.values())
        return True

    def tratar(self, op):
        tipo = op["op"]
        if tipo == "notif":
            for pub in op["pubs"]:
                self.cliente.recebe(pub, self.provider.current_time())
            return
        if tipo == "notif_sat":
            self.buffer_sat.append((op["sat"], op["pub"]))
            self.descarregar()
            return
        if self.id not in PSPEERS:
            self.enviar_ps(op)
            return

        if tipo == "publicar":
            pub = op["pub"]
            if self.guardar({"tipo": "pub", "pub": pub}):
                self.multicast({"tipo": "pub", "pub": pub})
                for sub in list(self.assinaturas.values()):
                    if sub["topico"] == pub["topico"] and sub["assinante"] != pub["autor"] and passa_filtro(pub, sub["filtro"]):
                        self.entregar(sub["assinante"], sub["tipo"], [pub])
        elif tipo == "assinar":
            sub = op["sub"]
            if self.guardar({"tipo": "sub", "sub": sub}):
                self.multicast({"tipo": "sub", "sub": sub})
            self.nao_lidas(sub["assinante"], sub["topico"], sub["filtro"], sub["tipo"], op["lidas"])
        elif tipo == "pedir":
            self.nao_lidas(op["assinante"], op["topico"], op["filtro"], op["tipo"], op["lidas"])
        elif tipo == "digest":
            self.chegou_digest(op)
        elif tipo == "completar":
            self.guardar(op["mud"])

    def nao_lidas(self, assinante, topico, filtro, tipo, lidas):
        lista = []
        for p in self.topicos[topico].values():
            if p["id"] not in lidas and p["autor"] != assinante and passa_filtro(p, filtro):
                lista.append(p)
        lista.sort(key=lambda p: (p["t"], p["id"]))
        if lista:
            self.entregar(assinante, tipo, lista)

    def entregar(self, assinante, tipo, lista):
        if tipo == "core":
            self.enviar_ps({"op": "notif", "pubs": lista}, assinante)
        else:
            for pub in lista:
                self.buffer_sat.append((assinante, pub))
            self.descarregar()

    def mandar_digest(self):
        ids = list(self.topicos["T1"]) + list(self.topicos["T2"])
        op = {"op": "digest", "de": self.id, "subs": list(self.assinaturas.values()), "pubs": ids}
        for p in PSPEERS:
            if p != self.id:
                self.enviar_ps(op, p)

    def chegou_digest(self, op):
        for sub in op["subs"]:
            self.guardar({"tipo": "sub", "sub": sub})
        for topico in TOPICOS:
            for pid in self.topicos[topico]:
                if pid not in op["pubs"]:
                    self.enviar_ps({"op": "completar", "mud": {"tipo": "pub", "pub": self.topicos[topico][pid]}}, op["de"])
        deles = [(s["assinante"], s["topico"], s["t"]) for s in op["subs"]]
        for sub in self.assinaturas.values():
            if (sub["assinante"], sub["topico"], sub["t"]) not in deles:
                self.enviar_ps({"op": "completar", "mud": {"tipo": "sub", "sub": sub}}, op["de"])

    def atualizar_rt_sat(self, sat, no, versao, repassar=True):
        if sat in self.rt_sat and self.rt_sat[sat][1] >= versao:
            return
        self.rt_sat[sat] = [no, versao]
        if repassar:
            self.enviar({"type": "sat_rt", "sat": sat, "no": no, "versao": versao})
        if no is not None:
            self.descarregar()

    def sat_chegou(self, msg):
        self.docados.add(msg["sat"])
        self.atualizar_rt_sat(msg["sat"], self.id, [self.provider.current_time(), self.id])
        for op in msg["ops"]:
            self.enviar_ps(op)

    def sat_saiu(self, sat):
        self.docados.discard(sat)
        self.atualizar_rt_sat(sat, None, [self.provider.current_time(), self.id])

    def descarregar(self):
        sobra = []
        for sat, pub in self.buffer_sat:
            no = None
            if sat in self.rt_sat:
                no = self.rt_sat[sat][0]
            if sat in self.docados:
                self.enviar({"type": "notif", "pub": pub}, sat)
            elif no is not None and no != self.id and no in self.rotas():
                self.enviar_ps({"op": "notif_sat", "sat": sat, "pub": pub}, no)
            else:
                sobra.append((sat, pub))
        self.buffer_sat = sobra

    def handle_timer(self, timer: str):
        t = self.provider.current_time()

        if timer == "girar":
            self.girar()
            self.provider.schedule_timer("girar", t + 0.05)

        if timer == "beacon":
            rotas = {}
            for dest, caminho in self.rotas().items():
                rotas[str(dest)] = caminho
            self.enviar({"type": "beacon", "id": self.id, "rotas": rotas})
            self.provider.schedule_timer("beacon", t + 0.25)

        if timer == "checar":
            peer, caminho = self.pspeer_perto()
            if self.caiu or peer is None:
                rota_usa[self.id] = set()
            else:
                rota_usa[self.id] = set(caminho)
            if self.id == 0:
                checar_falhas(t)
            self.provider.schedule_timer("checar", t + 0.1)

        if timer == "reenviar":
            pendentes = self.pendentes
            self.pendentes = []
            for p in pendentes:
                if t <= p["expira"]:
                    self.enviar_ps(p["op"], p["dest"], p["saltos"])
            self.descarregar()
            self.provider.schedule_timer("reenviar", t + 0.25)

        if timer == "ps":
            c = self.cliente
            if c.rng.random() < PROB_PUBLICAR:
                self.enviar_ps(c.publicar(c.rng.choice(TOPICOS), {"valor": round(c.rng.random(), 3)}, t))
            if c.rng.random() < PROB_ASSINAR:
                self.enviar_ps(c.assinar(t, "core"))
            for pedido in c.pedidos("core"):
                self.enviar_ps(pedido)
            self.provider.schedule_timer("ps", t + INTERVALO_PS)

        if timer == "digest":
            if self.id in PSPEERS:
                self.mandar_digest()
            self.provider.schedule_timer("digest", t + 5)

        if timer == "falha":
            k = round(t / INTERVALO_FALHA) - 1
            if k < len(agenda_falhas) and agenda_falhas[k] == self.id:
                self.caiu = True
                falhas.append({"no": self.id, "t0": t, "afetou": None, "rec_rota": None,
                               "divergiu": False, "rec_sync": None})
                logging.info("drone " + str(self.id) + " caiu")
                self.provider.schedule_timer("volta", t + DURACAO_FALHA)
            if t + INTERVALO_FALHA + DURACAO_FALHA <= DURACAO:
                self.provider.schedule_timer("falha", t + INTERVALO_FALHA)

        if timer == "volta":
            self.caiu = False
            self.enviar({"type": "pedir_rt", "id": self.id})

        if timer == "pintar":
            if self.caiu:
                self.vis.paint_node(self.id, (0, 0, 0))
            elif self.id in PSPEERS:
                self.vis.paint_node(self.id, (160, 32, 240))
            else:
                self.vis.paint_node(self.id, (255, 255, 255))
            self.provider.schedule_timer("pintar", t + 0.5)

    def handle_packet(self, message: str):
        if self.caiu:
            return
        msg = json.loads(message)
        tipo = msg.get("type")

        if tipo == "beacon":
            self.vizinhos[msg["id"]] = {"t": self.provider.current_time(), "rotas": msg["rotas"]}
            self.cache = (-1, {})
        elif tipo == "ps":
            if msg["prox"] == self.id:
                self.chegou_ps(msg)
        elif tipo == "sync":
            self.chegou_sync(msg)
        elif tipo == "hello":
            if math.dist(self.position, DOCKS[msg["face"]]) <= DOCK_RAIO:
                self.enviar({"type": "ack", "id": self.id}, msg["sat"])
        elif tipo == "req":
            if msg["para"] == self.id:
                self.sat_chegou(msg)
        elif tipo == "saiu":
            if msg["para"] == self.id:
                self.sat_saiu(msg["sat"])
        elif tipo == "sat_rt":
            self.atualizar_rt_sat(msg["sat"], msg["no"], msg["versao"])
        elif tipo == "pedir_rt":
            tabela = {}
            for sat in self.rt_sat:
                tabela[str(sat)] = self.rt_sat[sat]
            self.enviar({"type": "tabela_rt", "rt": tabela}, msg["id"])
        elif tipo == "tabela_rt":
            for sat in msg["rt"]:
                self.atualizar_rt_sat(int(sat), msg["rt"][sat][0], msg["rt"][sat][1], False)

    def handle_telemetry(self, telemetry: Telemetry):
        self.position = telemetry.current_position

    def finish(self):
        if self.id == 0:
            resumo()


def checar_falhas(t):
    iguais = len(set(tabelas.values())) <= 1
    for f in falhas:
        if f["rec_rota"] is None:
            usa = False
            for n in range(NUM_DRONES):
                if n != f["no"] and f["no"] in rota_usa.get(n, set()):
                    usa = True
            if f["afetou"] is None:
                f["afetou"] = usa
            if not usa:
                f["rec_rota"] = t - f["t0"]
            elif t > f["t0"] + DURACAO_FALHA:
                f["rec_rota"] = "voltou antes"
        if f["t0"] <= t <= f["t0"] + DURACAO_FALHA and not iguais:
            f["divergiu"] = True
        if f["divergiu"] and f["rec_sync"] is None and iguais and t > f["t0"]:
            f["rec_sync"] = t - f["t0"]


def percentil(valores, p):
    if not valores:
        return 0
    v = sorted(valores)
    return v[max(1, math.ceil(p / 100 * len(v))) - 1]


def estatisticas(valores):
    if not valores:
        return "sem dados"
    return "media=%.2fs p95=%.2fs p99=%.2fs" % (sum(valores) / len(valores), percentil(valores, 95), percentil(valores, 99))


def resumo():
    corte = DURACAO - 30
    ultima = {}
    for s in subs:
        chave = (s["assinante"], s["topico"])
        if s["t"] <= corte and (chave not in ultima or s["t"] >= ultima[chave]["t"]):
            ultima[chave] = s

    esperado = {}
    for pid in pubs:
        p = pubs[pid]
        if p["t"] > corte:
            continue
        esperado[pid] = set()
        for (a, topico), s in ultima.items():
            if topico == p["topico"] and a != p["autor"] and passa_filtro(p, s["filtro"]):
                esperado[pid].add(a)

    elegiveis = [pid for pid in esperado if esperado[pid]]
    completas = 0
    pares = 0
    pares_ok = 0
    for pid in elegiveis:
        tudo = True
        for a in esperado[pid]:
            pares += 1
            if (pid, a) in entregas:
                pares_ok += 1
            else:
                tudo = False
        if tudo:
            completas += 1

    maior = {}
    fora = 0
    for (pid, a) in entregas:
        p = pubs[pid]
        chave = (a, p["autor"], p["topico"])
        if p["seq"] < maior.get(chave, 0):
            fora += 1
        maior[chave] = max(maior.get(chave, 0), p["seq"])

    lat = []
    lat_vivo = []
    for (pid, a), t in entregas.items():
        p = pubs[pid]
        lat.append(t - p["t"])
        antes = [s for s in subs if s["assinante"] == a and s["topico"] == p["topico"] and s["t"] <= p["t"]]
        if antes and passa_filtro(p, antes[-1]["filtro"]):
            lat_vivo.append(t - p["t"])

    tempos_conv = [c["tempo"] for c in convergencia.values() if c["tempo"] is not None]
    nao_conv = 0
    for s in subs:
        c = (s["assinante"], s["topico"], s["t"])
        if c not in convergencia or convergencia[c]["tempo"] is None:
            nao_conv += 1

    janelas = {}
    for pid in guardadas:
        j = int(guardadas[pid] // 10)
        janelas[j] = janelas.get(j, 0) + 1
    janelas_ent = {}
    for t in entregas.values():
        j = int(t // 10)
        janelas_ent[j] = janelas_ent.get(j, 0) + 1

    rec_rotas = [f["rec_rota"] for f in falhas if f["afetou"] and not isinstance(f["rec_rota"], str)]
    rec_sync = [f["rec_sync"] for f in falhas if f["rec_sync"] is not None]

    logging.info("========== RESUMO ==========")
    logging.info("publicacoes: %d  assinaturas: %d  entregas: %d" % (len(pubs), len(subs), len(entregas)))
    logging.info("MDR: %d/%d (%.1f%%)  por assinante: %d/%d (%.1f%%)" % (
        completas, len(elegiveis), 100 * completas / max(len(elegiveis), 1),
        pares_ok, pares, 100 * pares_ok / max(pares, 1)))
    total_rec = recebidas["ok"] + recebidas["falsos"]
    logging.info("falsos positivos: %d/%d (%.1f%%)" % (recebidas["falsos"], total_rec, 100 * recebidas["falsos"] / max(total_rec, 1)))
    logging.info("falsos negativos: %d/%d (%.1f%%)" % (pares - pares_ok, pares, 100 * (pares - pares_ok) / max(pares, 1)))
    logging.info("fora de ordem: %d/%d (%.1f%%)" % (fora, len(entregas), 100 * fora / max(len(entregas), 1)))
    logging.info("latencia (todas): " + estatisticas(lat))
    logging.info("latencia (ao vivo): " + estatisticas(lat_vivo))
    logging.info("convergencia das assinaturas: " + estatisticas(tempos_conv) + "  (%d/%d nao chegaram nos 3 PSPeers)" % (nao_conv, len(subs)))
    logging.info("vazao: %.2f publicacoes/s  %.2f entregas/s  (pico em 10 s: %.1f pub/s, %.1f entregas/s)" % (
        len(guardadas) / DURACAO, len(entregas) / DURACAO,
        max(janelas.values()) / 10 if janelas else 0, max(janelas_ent.values()) / 10 if janelas_ent else 0))
    for f in falhas:
        if not f["afetou"]:
            logging.info("falha drone %d em %.0fs: nenhuma rota passava por ele" % (f["no"], f["t0"]))
        elif isinstance(f["rec_rota"], str):
            logging.info("falha drone %d em %.0fs: %s" % (f["no"], f["t0"], f["rec_rota"]))
        else:
            logging.info("falha drone %d em %.0fs: rotas refeitas em %.2fs" % (f["no"], f["t0"], f["rec_rota"]))
    logging.info("recuperacao das rotas: " + estatisticas(rec_rotas))
    logging.info("recuperacao da sincronizacao: " + estatisticas(rec_sync))
    logging.info("docks: " + str(docks))
