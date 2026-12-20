"""Run the RUA v0.2.7 MuJoCo fixture with the team's movable objects."""

import sys
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


def main():
    # Run from the RUA checkout, as for examples/mujoco_sim/run.py.
    fixture = Path.cwd() / "examples/mujoco_sim"
    sys.path.insert(0, str(fixture))
    import run
    from monitor import with_monitor

    run.serve_plants = with_monitor(run.serve_plants)

    scene = ET.parse(fixture / "environment.xml")
    objects = Path(__file__).resolve().with_name("objects.xml")
    ET.SubElement(scene.getroot(), "include", file=str(objects))
    with TemporaryDirectory() as directory:
        environment = Path(directory) / "environment.xml"
        scene.write(environment)
        # The upstream CLI exposes the socket directory but not the scene path.
        run.MujocoSettings = partial(run.MujocoSettings, environment=environment)
        run.command_line()


if __name__ == "__main__":
    main()
