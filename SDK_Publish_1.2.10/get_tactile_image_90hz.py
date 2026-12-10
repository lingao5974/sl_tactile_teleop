#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Read tactile raw images at a target rate of 90 Hz.

The script prints image metadata and measured acquisition rate:
  - frame id
  - image shape
  - dtype
  - min / max / mean pixel value
  - measured Hz
"""

import argparse
import time

import numpy as np

from tactile_sensor_reader import TactileSensorReader, image_info


def depth_to_u8(depth: np.ndarray, scale: float = 100.0) -> np.ndarray:
    d = np.asarray(depth)
    if d.size == 0:
        return d.astype(np.uint8)
    return (d * scale).clip(0, 255).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev_id", type=str, default="0", help="Device index or serial")
    ap.add_argument("--backend", type=str, default="cpu", choices=["cpu", "cuda", "Flux", "flux"])
    ap.add_argument("--target_hz", type=float, default=90.0)
    ap.add_argument("--duration", type=float, default=0.0, help="Seconds to run, 0 means forever")
    ap.add_argument("--display", action="store_true", help="Show raw image with OpenCV")
    ap.add_argument("--print_every", type=int, default=90, help="Print one image info every N frames")
    ap.add_argument("--no_raw", action="store_true", help="Disable raw image")
    ap.add_argument("--infer", action="store_true", help="Read infer image")
    ap.add_argument("--defm", action="store_true", help="Read deformation flow")
    ap.add_argument("--depth", action="store_true", help="Read depth image")
    ap.add_argument("--shear", action="store_true", help="Read shear flow")
    ap.add_argument("--enable_force", action="store_true", help="Read Fx/Fy/Fz/Mx/My/Mz with each image")
    ap.add_argument("--force_mode", type=str, default="pipeline", choices=["pipeline", "process"])
    ap.add_argument("--show_fps", action="store_true", help="Enable SDK FPS output")
    ap.add_argument("--remote_addr", type=str, default="10.42.0.224:50052")
    ap.add_argument("--pc_host", type=str, default="10.42.0.1")
    ap.add_argument("--pc_port", type=int, default=60000)
    args = ap.parse_args()

    cv2 = None
    put_arrows_on_image = None
    if args.display:
        import cv2
        from dmrobotics.utils import put_arrows_on_image

    start_time = time.perf_counter()

    reader = TactileSensorReader(
        dev_id=args.dev_id,
        target_hz=args.target_hz,
        backend=args.backend,
        enable_raw=not args.no_raw,
        enable_infer=args.infer,
        enable_deformation=args.defm,
        enable_depth=args.depth,
        enable_shear=args.shear,
        enable_force=args.enable_force,
        force_mode=args.force_mode,
        show_fps=args.show_fps,
        remote_addr=args.remote_addr,
        pc_host=args.pc_host,
        pc_port=args.pc_port,
    )

    print(f"Start reading tactile raw images at target_hz={reader.target_hz:.1f}")
    print("Press Ctrl+C to stop. If --display is used, press q in the image window to stop.")

    canvas_def = None
    canvas_shear = None

    try:
        for frame in reader.frames():
            now = time.perf_counter()
            if args.duration > 0 and now - start_time >= args.duration:
                break

            if args.print_every > 0 and reader.frame_count % args.print_every == 0:
                msg = f"fid={frame.fid} actual_hz={frame.actual_hz:.2f} {image_info(frame.img)}"
                if frame.infer_img is not None:
                    msg += f" infer_shape={frame.infer_img.shape}"
                if frame.deformation is not None:
                    msg += f" defm_shape={frame.deformation.shape}"
                if frame.shear is not None:
                    msg += f" shear_shape={frame.shear.shape}"
                if frame.depth is not None:
                    msg += f" depth_shape={frame.depth.shape}"
                if frame.force is not None:
                    fx, fy, fz, mx, my, mz = frame.force
                    msg += (
                        f" Fx={fx:+.3f} Fy={fy:+.3f} Fz={fz:+.3f}"
                        f" Mx={mx:+.3f} My={my:+.3f} Mz={mz:+.3f}"
                    )
                print(msg)

            if args.display:
                if frame.raw_img is not None:
                    cv2.imshow("raw", frame.raw_img)
                if frame.infer_img is not None:
                    cv2.imshow("infer", frame.infer_img)
                if frame.deformation is not None:
                    h, w = frame.deformation.shape[:2]
                    if canvas_def is None or canvas_def.shape[:2] != (h, w):
                        canvas_def = np.zeros((h, w, 3), np.uint8)
                    else:
                        canvas_def.fill(0)
                    cv2.imshow(
                        "deformation",
                        put_arrows_on_image(canvas_def, frame.deformation, step=16, scale=20.0),
                    )
                if frame.shear is not None:
                    h, w = frame.shear.shape[:2]
                    if canvas_shear is None or canvas_shear.shape[:2] != (h, w):
                        canvas_shear = np.zeros((h, w, 3), np.uint8)
                    else:
                        canvas_shear.fill(0)
                    cv2.imshow(
                        "shear",
                        put_arrows_on_image(canvas_shear, frame.shear, step=16, scale=20.0),
                    )
                if frame.depth is not None:
                    cv2.imshow("depth", depth_to_u8(frame.depth, scale=100.0))
                if (cv2.waitKey(1) & 0xFF) == ord("q"):
                    break

    except KeyboardInterrupt:
        pass
    finally:
        reader.close()
        if args.display:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
