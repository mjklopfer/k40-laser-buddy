"""Master accessory inventory and preparation defaults; no hardware activation."""
from typing import Literal
from power_mapping import PowerMapping
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Accessory(BaseModel):
    model_config = ConfigDict(extra='forbid')
    installed: bool = False
    connection: Literal['none','manual','gpio','relay'] = 'none'
    port: str = Field(default='', max_length=80)

    @model_validator(mode='after')
    def assignment(self):
        if self.installed and self.connection == 'none':
            raise ValueError('Installed accessory needs a connection type')
        if self.connection in ('gpio','relay') and not self.port.strip():
            raise ValueError('Specify BCM GPIO number or relay device/channel')
        if self.connection == 'gpio':
            if not self.port.isdigit() or not 0 <= int(self.port) <= 27:
                raise ValueError('GPIO port must be a BCM number from 0 to 27')
        return self


class CameraConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: bool = True
    source: Literal['picamera2'] = 'picamera2'
    camera_index: int = Field(default=0, ge=0, le=15)
    rotation: Literal[0, 90, 180, 270] = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False


class DangerousOptions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    laser_on_connect: bool = False
    auto_recover_worker: bool = False
    auto_process_latest_job: bool = False
    laser_after_worker_reset: bool = False
    home_before_job_flatbed: bool = False
    home_before_job_rotary: bool = False


class PreparationDefaults(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    end_action: Literal['return_to_start','stay_at_endpoint'] = 'return_to_start'
    power_control: Literal['front_panel','m3_pwm'] = 'front_panel'
    smax: float = Field(default=1000,ge=1,le=100000)
    y_scale: float = Field(default=1,ge=.01,le=100)
    air_assist_policy: Literal['reject','external'] = 'external'


class BedSize(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    width_mm: float = Field(default=300,gt=0,le=2000)
    height_mm: float = Field(default=200,gt=0,le=2000)


class MachineConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Literal[1] = 1
    air_assist: Accessory = Field(default_factory=Accessory)
    exhaust: Accessory = Field(default_factory=Accessory)
    m4_policy: Literal['reject','segment_power'] = 'reject'
    camera: CameraConfig = Field(default_factory=CameraConfig)
    power_mapping: PowerMapping = Field(default_factory=PowerMapping)
    dangerous_options: DangerousOptions = Field(default_factory=DangerousOptions)
    preparation_defaults: PreparationDefaults = Field(default_factory=PreparationDefaults)
    bed_size: BedSize = Field(default_factory=BedSize)


def capabilities(config):
    # Inventory cannot claim an implemented driver. Replace these flags only
    # when execution, timing and abort behavior have actually been implemented.
    return {name: dict(**getattr(config, name).model_dump(), controllable=False,
                      reason='Accessory output driver is not implemented')
            for name in ('air_assist','exhaust')}
