"""Binary-safe MeerK40t-style EGV export; JSON remains the exact execution plan.

Keep driver record boundaries: AT1 includes binary bytes, and '-' is a host
drain marker. Concatenated raw_b64 alone cannot preserve these semantics.
"""
import base64

HEADER = (b'Document type : LHYMICRO-GL file\n'
          b'File version: 1.0.01\n'
          b'Creator-Software: K40 Laser Buddy (MeerK40t driver records)\n'
          b'\n%0%0%0%0%\n')


def export_records(records):
    return HEADER + b''.join(payload + (b'-' if drain else b'') + b'\n'
                             for payload, drain, binary in records)


def from_plan(plan):
    if 'egv_b64' not in plan:
        raise ValueError('Prepare this job again to preserve EGV record boundaries')
    return base64.b64decode(plan['egv_b64'], validate=True)
