"""Generate a LUT JSON from measurements; no hardware I/O."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from power_mapping import PowerMapping,export_lut

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('calibration',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--max-overdrive',type=float,default=135)
    parser.add_argument('--normal-pwm-limit',type=float,default=48)
    parser.add_argument('--pwm-limit',type=float,default=76)
    args=parser.parse_args()
    document=json.loads(args.calibration.read_text(encoding='utf-8-sig'))
    if document.get('schema')!='k40-laser-buddy.power-calibration' or document.get('version')!=1:
        parser.error('Expected version 1 power-calibration JSON')
    config=PowerMapping(reference_current_ma=document['reference_current_ma'],
                        calibration_points=document['calibration_points'],
                        max_overdrive_percent=args.max_overdrive,
                        normal_pwm_limit=args.normal_pwm_limit,pwm_limit=args.pwm_limit)
    result=export_lut(config.model_dump())
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(f"Wrote {len(result['rows'])} rows to {args.output}; no hardware commands sent.")
if __name__=='__main__':
    main()
