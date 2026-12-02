import json
import logging

from gradysim.protocol.interface import IProtocol
from gradysim.protocol.messages.telemetry import Telemetry
from gradysim.protocol.messages.communication import SendMessageCommand
from gradysim.simulator.extension.visualization_controller import VisualizationController

INTERVALO = 4
TTL = 100


class Sensor(IProtocol):

    def initialize(self):
        self.id = self.provider.get_id()
        self.leituras = 0
        self.entregues = 0
        self.descartadas = 0
        self.relogio = 0
        self.inicio_lote = 0
        self.vis = VisualizationController(self)
        self.provider.schedule_timer("medir", self.provider.current_time() + INTERVALO)
        self.provider.schedule_timer("pintar", self.provider.current_time() + 1)

    def handle_timer(self, timer: str):
        if timer == "medir":
            self.relogio += 1
            if self.leituras > 0 and self.relogio - self.inicio_lote >= TTL:
                self.descartadas += self.leituras
                self.leituras = 0
                self.inicio_lote = self.relogio
            if self.leituras == 0:
                self.inicio_lote = self.relogio
            self.leituras += 1
            self.provider.schedule_timer("medir", self.provider.current_time() + INTERVALO)
        if timer == "pintar":
            if self.id % 2 == 1:
                self.vis.paint_node(self.id, (255, 105, 180))
            else:
                self.vis.paint_node(self.id, (0, 200, 200))
            self.provider.schedule_timer("pintar", self.provider.current_time() + 1)

    def handle_packet(self, message: str):
        msg = json.loads(message)
        if msg.get("type") == "coleta" and self.leituras > 0:
            self.provider.send_communication_command(SendMessageCommand(json.dumps(
                {"type": "leitura", "sensor": self.id, "qtd": self.leituras}), msg["sat"]))
            self.entregues += self.leituras
            self.leituras = 0
            self.inicio_lote = self.relogio

    def handle_telemetry(self, telemetry: Telemetry):
        pass

    def finish(self):
        logging.info("sensor " + str(self.id) + " entregou " + str(self.entregues) + " descartou " + str(self.descartadas))
