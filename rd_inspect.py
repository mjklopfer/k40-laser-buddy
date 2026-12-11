"""Bounded subprocess: interpret RD geometry without any device or USB objects."""
import json
import sys
from meerk40t.ruida.rdjob import RDJob, parse_commands, determine_magic_via_histogram
from meerk40t.core.units import UNITS_PER_MM


def inspect(data, magic=None):
    selected = determine_magic_via_histogram(data) if magic is None else magic
    job = RDJob(driver=None, magic=selected)
    commands = list(parse_commands(job.unswizzle(data)))
    if not commands or commands[-1] != b'\xd7':
        raise ValueError('Missing terminal Ruida EOF; incomplete or unsupported encoding')
    bounds = None
    moves = cuts = 0
    unknown = []
    def location(x, y, power):
        nonlocal bounds, moves, cuts
        x, y = x/UNITS_PER_MM, y/UNITS_PER_MM
        if bounds is None:
            bounds = [x, y, x, y]
        else:
            bounds = [min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y)]
        moves += 1
        cuts += bool(power)
        job.x, job.y = x*UNITS_PER_MM, y*UNITS_PER_MM
    job.plot_location = location
    job.channel = lambda text: unknown.append(text[:160]) if 'Unknown Command!' in text and len(unknown)<20 else None
    for command in commands:
        job.process(list(command))
    return {'interpretation': 'MeerK40t RD offline geometry estimate', 'magic': selected,
            'magic_evidence': 'transfer handshake' if magic is not None else 'histogram guess',
            'commands': len(commands), 'moves': moves, 'laser_on_moves': cuts,
            'bounds_mm': bounds, 'unknown_commands_sample': unknown,
            'nano_translation_available': False, 'hardware_verified': False,
            'warning': 'Not a safety validator. Power, raster coverage, rotary scale and physical position are unverified.'}


if __name__ == '__main__':
    try:
        content = sys.stdin.buffer.read(8*1024*1024+1)
        if len(content)>8*1024*1024:
            raise ValueError('File exceeds 8 MiB')
        print(json.dumps(inspect(content, int(sys.argv[1]) if len(sys.argv)>1 else None)))
    except Exception as exc:
        print(json.dumps({'error': f'{type(exc).__name__}: {exc}'}))
        sys.exit(1)
