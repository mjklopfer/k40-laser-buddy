"""Independent CSI snapshot producer. No laser/controller imports."""
import json
import os
from pathlib import Path
import time
from machine_config import MachineConfig

DATA = Path(os.environ.get("K40_CAMERA_DIR", "/run/k40-camera"))
DATA.mkdir(parents=True, exist_ok=True)
CONFIG=Path(os.environ.get('K40_DATA','/home/mklopfer/k40-controller/data'))/'machine-config.json'


def atomic(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def status(**values):
    atomic(DATA / "camera.json", json.dumps(values).encode())


def orient_frame(frame, settings):
    """Rotate clockwise, then mirror in the displayed coordinate system."""
    import cv2
    rotations = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180,
                 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
    if settings.rotation:
        frame = cv2.rotate(frame, rotations[settings.rotation])
    if settings.flip_horizontal or settings.flip_vertical:
        axis = -1 if settings.flip_horizontal and settings.flip_vertical else (1 if settings.flip_horizontal else 0)
        frame = cv2.flip(frame, axis)
    return frame


def main():
    camera = None
    selected = None
    available = []
    try:
        while True:
            settings=MachineConfig.model_validate_json(CONFIG.read_bytes()).camera if CONFIG.exists() else MachineConfig().camera
            if not settings.enabled:
                if camera:
                    camera.close();camera=None;selected=None
                status(ok=True,enabled=False,frame_time=0,error=None,available_cameras=available)
                time.sleep(1)
                continue
            if camera is None or selected != settings.camera_index:
                if camera:camera.close()
                # Disabled configuration never imports or opens camera hardware.
                import cv2
                from picamera2 import Picamera2
                available=[{'index':i,'model':entry.get('Model','Pi camera'),'id':entry.get('Id','')}
                           for i,entry in enumerate(Picamera2.global_camera_info())]
                selected=settings.camera_index
                camera=Picamera2(camera_num=selected)
                config=camera.create_video_configuration(main={"size":(960,720),"format":"RGB888"},
                                                         controls={"FrameRate":10},buffer_count=3)
                camera.configure(config);camera.start()
            frame = orient_frame(camera.capture_array(), settings)
            ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if not ok:
                raise RuntimeError("JPEG encoding failed")
            atomic(DATA / "camera.jpg", jpeg.tobytes())
            status(ok=True, enabled=True, camera_index=selected, available_cameras=available,
                   frame_time=time.time(), width=frame.shape[1], height=frame.shape[0], error=None)
            time.sleep(0.15)
    except Exception as exc:
        status(ok=False, frame_time=0, error=str(exc))
        raise
    finally:
        if camera:
            camera.close()


if __name__ == "__main__":
    main()
