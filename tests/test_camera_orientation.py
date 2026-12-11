import os
import tempfile
os.environ.setdefault('K40_CAMERA_DIR', tempfile.mkdtemp())
import numpy as np
import pytest
from machine_config import CameraConfig
from camera_worker import orient_frame


@pytest.mark.parametrize('rotation',[0,90,180,270])
@pytest.mark.parametrize('horizontal,vertical',[(False,False),(True,False),(False,True),(True,True)])
def test_orientation_geometry(rotation,horizontal,vertical):
    frame=np.arange(18,dtype=np.uint8).reshape(2,3,3)
    settings=CameraConfig(rotation=rotation,flip_horizontal=horizontal,flip_vertical=vertical)
    expected=np.rot90(frame,-rotation//90)
    if horizontal: expected=expected[:,::-1]
    if vertical: expected=expected[::-1]
    np.testing.assert_array_equal(orient_frame(frame,settings),expected)
    np.testing.assert_array_equal(frame,np.arange(18,dtype=np.uint8).reshape(2,3,3))
