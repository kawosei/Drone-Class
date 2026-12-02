import json
import logging
import math

from gradysim.protocol.interface import IProtocol
from gradysim.protocol.messages.telemetry import Telemetry
from gradysim.protocol.messages.communication import BroadcastMessageCommand, SendMessageCommand
from gradysim.protocol.messages.mobility import GotoCoordsMobilityCommand, SetSpeedMobilityCommand
from gradysim.simulator.extension.visualization_controller import VisualizationController

from T2Protocol import ALTURA, DOCKS, INTERVALO_PS, PROB_ASSINAR, VELOCIDADE, Cliente, docks

LONGE = 90


class Satelite(IProtocol):
    Faces = {9: "N", 10: "E", 11: "S", 12: "W"}

    Longe = {
        9: (0, LONGE, ALTURA),
        10: (LONGE, 0, ALTURA),
        11: (0, -LONGE, ALTURA),
        12: (-LONGE, 0, ALTURA)
    }

    SateliteID = {
        9: (255, 0, 0),
        10: (0, 255, 0),
        11: (0, 0, 255),
        12: (255, 255, 0)
    }

    def initialize(self):
        self.id = self.provider.get_id()
        self.face = self.Faces[self.id]
        self.dock = DOCKS[self.face]
        self.longe = self.Longe[self.id]
        self.position = self.longe

        self.estado = "indo"
        self.no = None
        self.leituras = {}
        self.cliente = Cliente(self.id, self.face)
        self.novas = 0
        self.vis = VisualizationController(self)

        self.provider.send_mobility_command(SetSpeedMobilityCommand(VELOCIDADE))
        self.provider.send_mobility_command(GotoCoordsMobilityCommand(*self.dock))
        t = self.provider.current_time()
        self.provider.schedule_timer("coleta", t + 1)
        self.provider.schedule_timer("ps", t + INTERVALO_PS)
        self.provider.schedule_timer("pintar", t + 1)

    def troca(self, no):
        self.estado = "trocando"
        self.no = no
        t = self.provider.current_time()
        ops = []
        for sensor in sorted(self.leituras):
            if sensor % 2 == 1:
                topico = "T1"
            else:
                topico = "T2"
            ops.append(self.cliente.publicar(topico, {"sensor": sensor, "qtd": self.leituras[sensor]}, t))
        for i in range(self.novas):
            ops.append(self.cliente.assinar(t, "sat"))
        ops += self.cliente.pedidos("sat")
        self.leituras = {}
        self.novas = 0
        self.provider.send_communication_command(SendMessageCommand(json.dumps(
            {"type": "req", "para": no, "sat": self.id, "ops": ops}), no))
        logging.info("satelite " + self.face + " atracou no drone " + str(no))
        self.provider.schedule_timer("fim", t + 1)

    def handle_timer(self, timer: str):
        t = self.provider.current_time()

        if timer == "hello":
            if self.estado == "esperando":
                self.provider.send_communication_command(BroadcastMessageCommand(json.dumps(
                    {"type": "hello", "sat": self.id, "face": self.face})))
                self.provider.schedule_timer("hello", t + 0.25)

        if timer == "fim":
            self.provider.send_communication_command(SendMessageCommand(json.dumps(
                {"type": "saiu", "para": self.no, "sat": self.id}), self.no))
            docks[self.face] = docks.get(self.face, 0) + 1
            self.estado = "voltando"
            self.no = None
            self.provider.send_mobility_command(GotoCoordsMobilityCommand(*self.longe))

        if timer == "coleta":
            if self.estado == "indo" or self.estado == "voltando":
                self.provider.send_communication_command(BroadcastMessageCommand(json.dumps(
                    {"type": "coleta", "sat": self.id})))
            self.provider.schedule_timer("coleta", t + 1)

        if timer == "ps":
            if self.cliente.rng.random() < PROB_ASSINAR:
                self.novas += 1
            self.provider.schedule_timer("ps", t + INTERVALO_PS)

        if timer == "pintar":
            if self.estado == "trocando":
                self.vis.paint_node(self.id, (255, 140, 0))
            else:
                self.vis.paint_node(self.id, self.SateliteID[self.id])
            self.provider.schedule_timer("pintar", t + 0.5)

    def handle_packet(self, message: str):
        msg = json.loads(message)
        tipo = msg.get("type")

        if tipo == "leitura":
            self.leituras[msg["sensor"]] = self.leituras.get(msg["sensor"], 0) + msg["qtd"]
        if tipo == "ack" and self.estado == "esperando":
            self.troca(msg["id"])
        if tipo == "notif":
            if self.cliente.recebe(msg["pub"], self.provider.current_time()):
                logging.info("satelite " + self.face + " recebeu " + msg["pub"]["id"])

    def handle_telemetry(self, telemetry: Telemetry):
        self.position = telemetry.current_position
        if self.estado == "indo" and math.dist(self.position, self.dock) < 1.5:
            self.estado = "esperando"
            self.provider.schedule_timer("hello", self.provider.current_time())
        if self.estado == "voltando" and math.dist(self.position, self.longe) < 1.5:
            self.estado = "indo"
            self.provider.send_mobility_command(GotoCoordsMobilityCommand(*self.dock))

    def finish(self):
        logging.info("satelite " + self.face + " leu " + str(len(self.cliente.lidas["T1"]) + len(self.cliente.lidas["T2"])))
