"""Current-to-PWM calibration, validated LUTs, and two-point quick calibration."""
from bisect import bisect_right
from functools import lru_cache
import math
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator

POINTS = ((0.,0.),(10.,4.),(20.,8.),(30.,12.5),(48.,19.),(50.,19.5),(60.,22.5),(70.,24.5))
MAX_REQUEST=135.
MAX_PWM=76.
MODEL='inverse-pchip-v1-terminal-tangent'

def _slopes(x,y):
    h=[b-a for a,b in zip(x,x[1:])]
    d=[(b-a)/step for a,b,step in zip(y,y[1:],h)]
    m=[0.]*len(x)
    for i in range(1,len(x)-1):
        if d[i-1]*d[i]>0:
            w1,w2=2*h[i]+h[i-1],h[i]+2*h[i-1]
            m[i]=(w1+w2)/(w1/d[i-1]+w2/d[i])
    def edge(h0,h1,d0,d1):
        v=((2*h0+h1)*d0-h0*d1)/(h0+h1)
        if v*d0<=0:return 0.
        if d0*d1<0 and abs(v)>3*abs(d0):return 3*d0
        return v
    m[0]=edge(h[0],h[1],d[0],d[1])
    m[-1]=edge(h[-1],h[-2],d[-1],d[-2])
    return tuple(m)

@lru_cache(maxsize=32)
def _curve(points):
    x=tuple(p[1] for p in points);y=tuple(p[0] for p in points)
    return x,y,_slopes(x,y)

def pwm_for_current(current,points=POINTS):
    """Inverse PCHIP within measurements; continuous terminal-tangent extension."""
    x,y,m=_curve(tuple(points))
    if current<=0:return 0.
    if current>=x[-1]:return y[-1]+(current-x[-1])*m[-1]
    i=bisect_right(x,current)-1
    h=x[i+1]-x[i];t=(current-x[i])/h
    return ((2*t**3-3*t*t+1)*y[i]+(t**3-2*t*t+t)*h*m[i]
            +(-2*t**3+3*t*t)*y[i+1]+(t**3-t*t)*h*m[i+1])

def current_for_pwm(pwm,points=POINTS):
    x,y,m=_curve(tuple(points))
    if pwm<=0:return 0.
    if pwm>=y[-1]:
        return x[-1]+(pwm-y[-1])/m[-1] if m[-1]>0 else x[-1]
    lo,hi=0.,x[-1]
    for _ in range(60):
        mid=(lo+hi)/2
        if pwm_for_current(mid,points)<pwm:lo=mid
        else:hi=mid
    return (lo+hi)/2

class PowerMapping(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    mode: Literal['spline_lut','dual_linear','uploaded_lut']='spline_lut'
    reference_current_ma: float=Field(default=19,gt=0,le=100)
    allow_overdrive: bool=False
    max_overdrive_percent: float=Field(default=135,gt=100,le=1000)
    # Independent ceilings: an imported table never supplies/raises these.
    normal_pwm_limit: float=Field(default=48,gt=0,le=76)
    pwm_limit: float=Field(default=76,gt=0,le=76)
    calibration_points: tuple[tuple[float,float],...]=POINTS
    normal_point_pwm: float=Field(default=48,gt=0,le=76)
    overdrive_point_percent: float=Field(default=135,gt=100,le=1000)
    overdrive_point_pwm: float=Field(default=75.75,gt=0,le=76)
    uploaded_pwm: tuple[float,...] | None=None

    @model_validator(mode='before')
    @classmethod
    def migrate_panel_reference(cls,values):
        if isinstance(values,dict) and 'panel_at_100_percent' in values:
            values=dict(values)
            panel=float(values.pop('panel_at_100_percent'))
            if not math.isfinite(panel) or not 0<panel<=70:
                raise ValueError('Legacy panel reference must be within measured range (0,70]')
            values.setdefault('reference_current_ma',current_for_pwm(panel))
            values.setdefault('normal_pwm_limit',panel)
        return values

    @model_validator(mode='after')
    def validate_calibration(self):
        if abs(self.max_overdrive_percent*10-round(self.max_overdrive_percent*10))>1e-8:
            raise ValueError('Maximum overdrive must use 0.1% increments')
        p=self.calibration_points
        if not 3<=len(p)<=100 or p[0]!=(0.,0.):
            raise ValueError('Calibration requires a zero anchor and 2–99 measured points')
        if any(not math.isfinite(v) for pair in p for v in pair):
            raise ValueError('Calibration points must be finite')
        if any(not 0<=pwm<=76 or not 0<=ma<=100 for pwm,ma in p):
            raise ValueError('Calibration point exceeds supported PWM/current range')
        if any(a[0]>=b[0] or a[1]>=b[1] for a,b in zip(p,p[1:])):
            raise ValueError('Calibration PWM and current must strictly increase')
        if self.mode!='dual_linear' and self.reference_current_ma>p[-1][1]:
            raise ValueError('Normal reference current must be within calibration measurements')
        if self.normal_pwm_limit>self.pwm_limit:
            raise ValueError('Normal PWM ceiling exceeds overall ceiling')
        if self.mode=='dual_linear' and (self.normal_point_pwm>self.normal_pwm_limit or self.overdrive_point_pwm<self.normal_point_pwm):
            raise ValueError('Quick-calibration points must increase and fit normal ceiling')
        if self.mode=='dual_linear' and self.overdrive_point_pwm>self.pwm_limit:
            raise ValueError('Overdrive point exceeds PWM ceiling')
        if self.mode=='dual_linear' and (self.overdrive_point_percent<self.max_overdrive_percent or self.overdrive_point_pwm<=self.normal_point_pwm):
            raise ValueError('Quick-calibration upper point must cover configured maximum and increase PWM')
        if self.uploaded_pwm is not None:
            validate_lut_values(self.uploaded_pwm,self.normal_pwm_limit,self.pwm_limit,self.max_overdrive_percent)
        if self.mode=='uploaded_lut' and self.uploaded_pwm is None:
            raise ValueError('Upload a LUT before selecting uploaded LUT mode')
        return self

def validate_lut_values(values,normal_limit,pwm_limit,max_request=135.):
    count=round(max_request*10)+1
    if len(values)!=count:raise ValueError(f'LUT requires {count} entries (0–{max_request:g}%, step 0.1%)')
    if values[0]!=0:raise ValueError('Zero request must be zero PWM')
    previous=0.
    for i,value in enumerate(values):
        if not math.isfinite(value) or value<previous or value<0:
            raise ValueError('LUT PWM must be finite, nonnegative and nondecreasing')
        if value>min(MAX_PWM,pwm_limit) or (i<=1000 and value>normal_limit):
            raise ValueError(f'LUT entry {i/10:.1f}% exceeds independent PWM ceiling')
        previous=value

@lru_cache(maxsize=32)
def _build_lut(config_json):
    cfg=PowerMapping.model_validate_json(config_json)
    rows=[]
    for index in range(round(cfg.max_overdrive_percent*10)+1):
        request=index/10;target=cfg.reference_current_ma*request/100
        if cfg.mode=='uploaded_lut':
            raw=cfg.uploaded_pwm[index]
        elif cfg.mode=='dual_linear':
            raw=(request*cfg.normal_point_pwm/100 if request<=100 else
                 cfg.normal_point_pwm+(request-100)*(cfg.overdrive_point_pwm-cfg.normal_point_pwm)/(cfg.overdrive_point_percent-100))
        else:raw=pwm_for_current(target,cfg.calibration_points)
        cap=cfg.normal_pwm_limit if index<=1000 else cfg.pwm_limit
        pwm=min(cap,cfg.pwm_limit,MAX_PWM,raw)
        if not math.isfinite(pwm) or pwm<0:raise ValueError('Invalid calculated PWM')
        if cfg.mode=='dual_linear':
            achieved=(100*pwm/cfg.normal_point_pwm if pwm<=cfg.normal_point_pwm else 100+(pwm-cfg.normal_point_pwm)*(cfg.overdrive_point_percent-100)/(cfg.overdrive_point_pwm-cfg.normal_point_pwm))
            estimated=cfg.reference_current_ma*achieved/100
        else:estimated=current_for_pwm(pwm,cfg.calibration_points)
        rows.append((target,pwm,estimated,raw>cap or raw>cfg.pwm_limit or raw>MAX_PWM))
    # Catch discontinuities caused by incompatible normal/overdrive settings.
    validate_lut_values(tuple(r[1] for r in rows),cfg.normal_pwm_limit,cfg.pwm_limit,cfg.max_overdrive_percent)
    return tuple(rows)

def power_lut(reference_current_ma=19.,settings=None):
    cfg=PowerMapping.model_validate(settings or {'reference_current_ma':reference_current_ma})
    return _build_lut(cfg.model_dump_json())

def _map_request(requested_percent,cfg,rows):
    request=float(requested_percent)
    if not math.isfinite(request) or request<0:raise ValueError('Power must be finite and nonnegative')
    if request>cfg.max_overdrive_percent:raise ValueError(f'Power exceeds {cfg.max_overdrive_percent:g}% configured overdrive maximum')
    if request>100 and not cfg.allow_overdrive:raise ValueError('Power above 100% requires Allow over 100%')
    index=int(math.floor(request*10+0.5))
    target,pwm,current,capped=rows[index]
    evidence=('extrapolated above measured current range' if current>cfg.calibration_points[-1][1] else
              'modeled below first measured current' if 0<current<cfg.calibration_points[1][1] else
              'laser off' if pwm==0 else 'calibration model estimate')
    if cfg.mode=='dual_linear':evidence='two-point linear approximation'
    return {'requested_percent':request,'lookup_percent':index/10,'target_current_ma':target,
            'panel_equivalent_percent':pwm,'m3_pwm_percent':pwm,'estimated_current_ma':current,
            'pwm_capped':capped,'mapping_model':MODEL if cfg.mode=='spline_lut' else cfg.mode,
            'current_evidence':evidence,'m3_evidence':'assumed 1:1 panel equivalence; not measured'}

def make_mapper(settings):
    cfg=PowerMapping.model_validate(settings)
    rows=_build_lut(cfg.model_dump_json())
    return lambda request:_map_request(request,cfg,rows)

def map_power(requested_percent,settings):
    return make_mapper(settings)(requested_percent)

def export_lut(settings):
    cfg=PowerMapping.model_validate(settings)
    rows=_build_lut(cfg.model_dump_json())
    return {'schema':'k40-laser-buddy.power-lut','version':1,'step_percent':0.1,
            'model':MODEL if cfg.mode=='spline_lut' else cfg.mode,
            'reference_current_ma':cfg.reference_current_ma,'max_request_percent':cfg.max_overdrive_percent,
            'calibration_points':cfg.calibration_points,'measured_max_current_ma':cfg.calibration_points[-1][1],
            'rows':[{'requested_percent':i/10,'pwm_percent':r[1],
                     'target_current_ma':r[0],'estimated_current_ma':r[2],'capped':r[3],
                     'region':('two-line approximation' if cfg.mode=='dual_linear' else 'extrapolated' if r[0]>cfg.calibration_points[-1][1] else 'assumed low end' if 0<r[0]<cfg.calibration_points[1][1] else 'off' if i==0 else 'calibrated range')}
                    for i,r in enumerate(rows)]}

def import_lut(document,settings):
    cfg=PowerMapping.model_validate(settings)
    if not isinstance(document,dict) or document.get('schema')!='k40-laser-buddy.power-lut' or document.get('version')!=1:
        raise ValueError('Unsupported LUT schema/version')
    if document.get('step_percent')!=0.1:raise ValueError('LUT step must be 0.1%')
    if document.get('reference_current_ma')!=cfg.reference_current_ma:
        raise ValueError('LUT current reference differs from configured reference')
    if document.get('max_request_percent')!=cfg.max_overdrive_percent:
        raise ValueError('LUT coverage must match configured overdrive maximum')
    rows=document.get('rows')
    if not isinstance(rows,list) or len(rows)!=round(cfg.max_overdrive_percent*10)+1:raise ValueError('LUT does not cover configured maximum in 0.1% steps')
    values=[]
    for i,row in enumerate(rows):
        if not isinstance(row,dict) or type(row.get('requested_percent')) not in (int,float) or row['requested_percent']!=i/10:
            raise ValueError('LUT requests must be unique, ordered 0.1% entries through configured maximum')
        value=row.get('pwm_percent')
        if type(value) not in (int,float):raise ValueError('LUT PWM must be numeric')
        values.append(value)
    validate_lut_values(values,cfg.normal_pwm_limit,cfg.pwm_limit,cfg.max_overdrive_percent)
    # Import only the table. Ignore any claimed limits/current estimates in file.
    result=cfg.model_dump();result.update(mode='uploaded_lut',uploaded_pwm=values)
    result=PowerMapping.model_validate(result)
    _build_lut(result.model_dump_json())
    return result
