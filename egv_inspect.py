"""Offline interpretation only. Never imports a USB controller or sends commands."""
import json
import sys
from meerk40t.lihuiyu.parser import LihuiyuParser


def inspect_bytes(data, board="M3", format="egv"):
    if not data:
        raise ValueError("Empty job")
    payload = LihuiyuParser.remove_header(data) if format == "egv" else data
    if not payload:
        raise ValueError("EGV header not recognized; choose raw only for a headerless Lhymicro-GL stream")
    parser = LihuiyuParser()
    parser.board = board
    stats = {"moves": 0, "laser_on_moves": 0, "bounds_mils": [0, 0, 0, 0]}

    def position(p):
        if p is None:
            return
        x0, y0, x1, y1 = p
        stats["moves"] += 1
        stats["laser_on_moves"] += int(bool(parser.laser))
        b = stats["bounds_mils"]
        b[:] = [min(b[0], x0, x1), min(b[1], y0, y1), max(b[2], x0, x1), max(b[3], y0, y1)]

    parser.position = position
    parser.write(payload)
    return {**stats, "payload_bytes": len(payload), "board_profile": board,
            "interpretation": "MeerK40t offline estimate", "pwm_verified": False,
            "warning": "Parser acceptance is not hardware validation. Bounds, power, and completion are unverified."}


if __name__ == "__main__":
    try:
        print(json.dumps(inspect_bytes(sys.stdin.buffer.read(), sys.argv[1], sys.argv[2])))
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(1)
