"""Validate the native FH1T physics and steering packets using the game-free telemetry probe."""
from pathlib import Path
import os
import socket
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'launcher'))
from forza_launcher.haptics.telemetry import Decoder


def check_packet_format(physics_mode):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as data_receiver:
        receiver.bind(('127.0.0.1', 0))
        receiver.settimeout(3)
        env = dict(os.environ, FORZA_TELEMETRY_PORT=str(receiver.getsockname()[1]),
                   FORZA_TELEMETRY_TOKEN='0000000000000001', FORZA_TELEMETRY_PHYSICS=physics_mode)
        diagnostic = physics_mode == '3'
        if len(sys.argv) > 2:
            data_receiver.bind(('127.0.0.1', 0))
            env.update(FORZA_DATA_OUT_ENABLE='1', FORZA_DATA_OUT_IP='127.0.0.1',
                       FORZA_DATA_OUT_PORT=str(data_receiver.getsockname()[1]))
        proc = subprocess.Popen([sys.argv[1], *(['--world-gate'] if diagnostic else sys.argv[2:])], env=env)
        try:
            decoder = Decoder(1)
            frames = [decoder.decode(receiver.recvfrom(4096)[0]) for _ in range(6)]
            assert all(f is not None for f in frames)
            for frame, steering in zip(frames[:3], (-.25, .75, 0.)):
                assert frame.active and frame.physics is not None
                assert abs(frame.physics[0] - 4774.648) < .1
                assert frame.physics[6:10] == (.25, 1.25, 2.25, 3.25)
                assert frame.physics[10] == 1
                assert frame.steer == -128
                assert frame.processed_steer == (steering if physics_mode in ('2', '3') else None)
                assert frame.simulation_driving is (True if diagnostic else None)
            assert not frames[3].active
            assert frames[4].physics is None and frames[5].physics is None
            assert frames[4].processed_steer is None and frames[5].processed_steer is None
            if diagnostic:
                assert all(f.simulation_driving is False for f in frames[3:])
                quiet, stale, invalid, paused = [decoder.decode(receiver.recv(4096)) for _ in range(4)]
                assert quiet.physics[2] == 20. and quiet.simulation_driving and not quiet.active
                assert stale.physics and not stale.simulation_driving and stale.flags & 2 == 0
                assert invalid.car and invalid.physics is None and not invalid.simulation_driving
                assert paused.physics and paused.flags & 2 and not paused.active and not paused.simulation_driving
            assert proc.wait(timeout=3) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__ == '__main__':
    for mode in ('1', '2', '3'):
        check_packet_format(mode)
    print('FH1T v2/v3/v4 UDP, steering, quiet driving, pause, stale input and invalid car checks passed')
