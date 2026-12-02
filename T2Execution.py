import asyncio
from T2Protocol import Drone, OFFSETS
from T2Satelite import Satelite
from T2Sensor import Sensor
from gradysim.simulator.handler.timer import TimerHandler
from gradysim.simulator.handler.visualization import VisualizationHandler, VisualizationConfiguration
from gradysim.simulator.simulation import SimulationBuilder, SimulationConfiguration
from gradysim.simulator.handler.communication import CommunicationHandler, CommunicationMedium
from gradysim.simulator.handler.mobility import MobilityHandler

def main():
    config = SimulationConfiguration(duration=300, real_time=True)

    builder = SimulationBuilder(config)

    for i in range(9):
        builder.add_node(Drone, (OFFSETS[i][0], OFFSETS[i][1], 15))

    builder.add_node(Satelite, (0, 90, 15))
    builder.add_node(Satelite, (90, 0, 15))
    builder.add_node(Satelite, (0, -90, 15))
    builder.add_node(Satelite, (-90, 0, 15))

    builder.add_node(Sensor, (-19.1, -79.1, 0))
    builder.add_node(Sensor, (18.6, -80.7, 0))
    builder.add_node(Sensor, (-9.1, -60.8, 0))
    builder.add_node(Sensor, (-68.0, -8.2, 0))
    builder.add_node(Sensor, (-58.9, 13.4, 0))
    builder.add_node(Sensor, (84.9, -2.6, 0))
    builder.add_node(Sensor, (-85.2, 24.9, 0))
    builder.add_node(Sensor, (-63.5, 24.1, 0))
    builder.add_node(Sensor, (3.5, 61.9, 0))
    builder.add_node(Sensor, (-19.7, 84.9, 0))
    builder.add_node(Sensor, (12.9, 80.7, 0))

    builder.add_handler(CommunicationHandler(CommunicationMedium(transmission_range=30)))

    builder.add_handler(MobilityHandler())

    builder.add_handler(TimerHandler())

    builder.add_handler(VisualizationHandler(
        VisualizationConfiguration(x_range=(-150,150), y_range=(-150,150),z_range=(0,20), open_browser=True)
    ))

    simulation = builder.build()

    asyncio.set_event_loop(asyncio.new_event_loop())

    simulation.start_simulation()


if __name__ == "__main__":
    main()
