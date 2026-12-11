import pytest
from power_mapping import map_power, power_lut, pwm_for_current, current_for_pwm, POINTS
from job_compile import compile_job


def test_calibration_knots_and_monotonicity():
    for pwm,ma in POINTS:
        assert pwm_for_current(ma)==pytest.approx(pwm)
        assert current_for_pwm(pwm)==pytest.approx(ma)
    rows=power_lut()
    assert len(rows)==1351
    assert all(a[1]<=b[1] for a,b in zip(rows,rows[1:]))
    assert max(r[1] for r in rows)<=76
    for target,pwm,estimated,capped in rows:
        if not capped:assert estimated==pytest.approx(target,abs=1e-10)
        else:assert pwm==76 and estimated<target


def test_default_mapping_and_current_estimate():
    assert map_power(0,{})['m3_pwm_percent']==0
    half=map_power(50,{})
    assert half['target_current_ma']==pytest.approx(9.5)
    assert half['estimated_current_ma']==pytest.approx(9.5)
    assert 23<half['m3_pwm_percent']<24
    assert map_power(100,{})['m3_pwm_percent']==pytest.approx(48)
    assert map_power(100,{})['estimated_current_ma']==pytest.approx(19)
    with pytest.raises(ValueError):map_power(100.001,{})
    over=map_power(135,{'allow_overdrive':True})
    assert over['target_current_ma']==pytest.approx(25.65)
    assert over['m3_pwm_percent']==76 and over['pwm_capped']
    assert 'extrapolated' in over['current_evidence']
    for invalid in [-1,135.001,999,float('nan'),float('inf')]:
        with pytest.raises(ValueError):map_power(invalid,{'allow_overdrive':True})


def test_lut_rounding_and_reference():
    assert map_power(50.04,{})['lookup_percent']==50
    assert map_power(50.05,{})['lookup_percent']==50.1
    assert map_power(.04,{})['m3_pwm_percent']==0
    assert map_power(100,{'panel_at_100_percent':30})['target_current_ma']==pytest.approx(12.5)
    assert map_power(100,{'panel_at_100_percent':30})['m3_pwm_percent']==pytest.approx(30)
    with pytest.raises(ValueError):map_power(50,{'panel_at_100_percent':71})


def test_compiler_mapping_snapshot_and_overdrive():
    body=b'M3 S1000\nG1 X1 F600\nM5\nM2\n'
    plan=compile_job(body,'gcode',power_mapping={'panel_at_100_percent':48,'allow_overdrive':False})
    assert plan['power_examples'][0]['m3_pwm_percent']==pytest.approx(48)
    with pytest.raises(ValueError):compile_job(body.replace(b'S1000',b'S1250'),'gcode',power_mapping={})
    plan=compile_job(body.replace(b'S1000',b'S1250'),'gcode',power_mapping={'allow_overdrive':True})
    assert plan['power_examples'][0]['target_current_ma']==pytest.approx(23.75)
    assert plan['power_examples'][0]['m3_pwm_percent']==pytest.approx(pwm_for_current(23.75))
    plan=compile_job(body.replace(b'S1000',b'S1350'),'gcode',power_mapping={'allow_overdrive':True})
    assert 'PWM limited by configured ceiling; target current clipped.' in plan['warnings']
    with pytest.raises(ValueError):compile_job(body.replace(b'S1000',b'S1351'),'gcode',power_mapping={'allow_overdrive':True})


def test_dual_linear_points_and_coefficients():
    from power_mapping import PowerMapping
    cfg={'mode':'dual_linear','allow_overdrive':True}
    assert map_power(50,cfg)['m3_pwm_percent']==pytest.approx(24)
    assert map_power(100,cfg)['m3_pwm_percent']==pytest.approx(48)
    assert map_power(135,cfg)['m3_pwm_percent']==pytest.approx(75.75)
    with pytest.raises(ValueError):
        PowerMapping(mode='dual_linear',max_overdrive_percent=150)
    with pytest.raises(ValueError):
        PowerMapping(mode='dual_linear',normal_point_pwm=49)

def test_lut_roundtrip_and_rejected_math_errors():
    from copy import deepcopy
    from power_mapping import export_lut,import_lut
    doc=export_lut({})
    cfg=import_lut(doc,{}).model_dump()
    assert map_power(50,cfg)['m3_pwm_percent']==pytest.approx(map_power(50,{})['m3_pwm_percent'])
    assert not cfg['allow_overdrive']
    for index,value in [(0,1),(500,-1),(500,float('nan')),(500,float('inf')),(1000,49),(1350,77),(600,0)]:
        bad=deepcopy(doc);bad['rows'][index]['pwm_percent']=value
        with pytest.raises(ValueError):import_lut(bad,{})
    for mutate in [
        lambda d:d['rows'].pop(),
        lambda d:d['rows'][4].update(requested_percent=.3),
        lambda d:d.update(reference_current_ma=20),
        lambda d:d.update(max_request_percent=150),
    ]:
        bad=deepcopy(doc);mutate(bad)
        with pytest.raises(ValueError):import_lut(bad,{})
    doc.update(normal_pwm_limit=100,pwm_limit=100,allow_overdrive=True)
    cfg=import_lut(doc,{}).model_dump()
    assert cfg['normal_pwm_limit']==48 and cfg['pwm_limit']==76 and not cfg['allow_overdrive']

def test_configured_max_requires_table_coverage():
    from power_mapping import PowerMapping,export_lut,import_lut
    doc=export_lut({'max_overdrive_percent':150})
    assert len(doc['rows'])==1501
    assert doc['rows'][-1]['requested_percent']==150
    cfg=import_lut(doc,{'max_overdrive_percent':150,'allow_overdrive':True})
    assert map_power(150,cfg.model_dump())['m3_pwm_percent']<=76
    with pytest.raises(ValueError):map_power(150.01,cfg.model_dump())
    changed=cfg.model_dump();changed['max_overdrive_percent']=160
    with pytest.raises(ValueError):PowerMapping.model_validate(changed)
    with pytest.raises(ValueError):PowerMapping(max_overdrive_percent=135.01)

def test_invalid_calibration_points():
    from power_mapping import PowerMapping
    for points in [[(0,0),(20,4),(10,8)],[(0,0),(10,4),(20,4)],[(1,0),(10,4),(20,8)],[(0,0),(10,float('nan')),(20,8)]]:
        with pytest.raises(ValueError):PowerMapping(calibration_points=points)


def test_compiler_mapper_snapshots_configuration():
    from power_mapping import make_mapper
    settings={'reference_current_ma':19,'allow_overdrive':True}
    mapper=make_mapper(settings)
    settings['reference_current_ma']=8
    settings['allow_overdrive']=False
    assert mapper(100)['target_current_ma']==pytest.approx(19)
    assert mapper(125)['target_current_ma']==pytest.approx(23.75)
