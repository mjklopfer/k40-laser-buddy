"""Stored experimental settings. Processing is intentionally disabled pending measurements."""
from pydantic import BaseModel, Field, ConfigDict


class Calibration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    enabled:bool=False
    rotary_mode:bool=False
    backlash_x_mils:float=Field(default=0,ge=0,le=100)
    backlash_y_mils:float=Field(default=0,ge=0,le=100)
    hv_lead_factor:float=Field(default=0,ge=0,le=1)
    min_strike_power:float=Field(default=0,ge=0,le=1000)
    max_power:float=Field(default=1000,ge=0,le=1000)
    power_gamma:float=Field(default=1,ge=.1,le=5)
    pwm_buckets:int=Field(default=0,ge=0,le=256)
    rotary_max_speed_mms:float=Field(default=40,ge=.1,le=500)
    acceleration_override:int=Field(default=0,ge=0,le=4)


class Preset(BaseModel):
    name:str=Field(min_length=1,max_length=80)
    settings:Calibration
