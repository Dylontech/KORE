import json
import subprocess

import pytest

from kore import ducking


@pytest.fixture
def volumes(monkeypatch):
    volumes = {"10": 1.0, "11": 0.5, "12": 0.0, "13": 1.0}

    def run(*argv):
        if argv[0] == "pw-dump":
            return json.dumps([{"id": 1, "info": None}, {"id": 9, "type": "PipeWire:Interface:Client", "info": {"props": {
                "media.class": "Stream/Output/Audio"}}}, {"id": 2, "info": {"props": {"media.class": "Audio/Sink"}}}] + [
                {"id": int(number), "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Stream/Output/Audio",
                                                       "application.name": "Kore" if number == "13" else "Spotify"}}}
                for number in volumes])
        if argv[2] not in volumes:
            raise subprocess.CalledProcessError(1, argv)
        if argv[1] == "set-volume":
            volumes[argv[2]] = float(argv[3])
        return f"Volume: {volumes[argv[2]]:.2f}"

    monkeypatch.setattr(ducking, "_run", run)
    return volumes


def test_each_program_gets_its_volume_back(volumes):
    assert ducking._streams() == ["10", "11", "12"]
    ducker = ducking.Ducker()
    ducker._lower()
    ducker._lower()  # Never twice.
    assert volumes == {"10": 0.3, "11": 0.15, "12": 0.0, "13": 1.0}
    ducker._restore()
    assert volumes == {"10": 1.0, "11": 0.5, "12": 0.0, "13": 1.0}


def test_closing_restores_what_is_left(volumes):
    ducker = ducking.Ducker()
    ducker._lower()
    del volumes["10"]  # Closed meanwhile.
    volumes["11"] = 0.8  # Moved by the user.
    ducker.lower()
    ducker.close()
    assert volumes == {"11": 0.8, "12": 0.0, "13": 1.0}


def test_without_pipewire_nothing_happens(monkeypatch):
    def fail(*_):
        raise FileNotFoundError
    monkeypatch.setattr(ducking, "_run", fail)
    ducker = ducking.Ducker()
    ducker._lower()
    ducker.close()
