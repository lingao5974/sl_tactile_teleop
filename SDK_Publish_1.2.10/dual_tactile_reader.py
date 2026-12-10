#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Read two tactile sensors at the same time.

One worker process is used per sensor. The main process receives the newest
frame status, prints status for both sensors, and can optionally display images
inside each sensor worker to avoid copying large arrays through IPC.
"""

import argparse
import multiprocessing as mp
import queue
import time
from typing import Dict, Optional

import numpy as np

from tactile_sensor_reader import TactileSensorReader


DEFAULT_PC_HOST = "192.168.127.100"
DEFAULT_REMOTE_0 = "192.168.127.10:50051"
DEFAULT_REMOTE_1 = "192.168.127.10:50052"
DEFAULT_PORT_0 = 60000
DEFAULT_PORT_1 = 60001


def depth_to_u8(depth: np.ndarray, scale: float = 100.0) -> np.ndarray:
    return (np.asarray(depth) * scale).clip(0, 255).astype(np.uint8)


def queue_put_latest(out_queue: mp.Queue, item: dict) -> None:
    try:
        out_queue.put_nowait(item)
        return
    except queue.Full:
        pass

    try:
        out_queue.get_nowait()
    except Exception:
        pass

    try:
        out_queue.put_nowait(item)
    except Exception:
        pass


def sensor_worker(desc: dict, out_queue: mp.Queue, stop_event: mp.Event) -> None:
    name = desc["name"]
    cv2 = None
    put_arrows_on_image = None
    canvases: Dict[str, np.ndarray] = {}

    if desc["display"]:
        import cv2
        from dmrobotics.utils import put_arrows_on_image

    try:
        reader = TactileSensorReader(
            dev_id=desc["dev_id"],
            target_hz=desc["target_hz"],
            backend=desc["backend"],
            enable_raw=desc["enable_raw"],
            enable_infer=desc["enable_infer"],
            enable_deformation=desc["enable_deformation"],
            enable_depth=desc["enable_depth"],
            enable_shear=desc["enable_shear"],
            enable_force=desc["enable_force"],
            force_mode=desc["force_mode"],
            show_fps=desc["show_fps"],
            remote_addr=desc["remote_addr"],
            pc_host=desc["pc_host"],
            pc_port=desc["pc_port"],
        )
    except Exception as e:
        queue_put_latest(out_queue, {"name": name, "type": "error", "error": repr(e)})
        return

    queue_put_latest(out_queue, {"name": name, "type": "status", "status": "connected"})
    last_report = 0.0
    report_interval = max(0.1, float(desc["report_interval"]))
    read_sum = 0.0
    read_count = 0
    read_max = 0.0

    try:
        while not stop_event.is_set():
            read_t0 = time.perf_counter()
            frame = reader.read()
            read_dt = time.perf_counter() - read_t0
            if frame is None:
                continue
            read_sum += read_dt
            read_count += 1
            read_max = max(read_max, read_dt)

            if desc["display"]:
                display_frame_in_worker(cv2, put_arrows_on_image, name, frame, canvases)
                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    stop_event.set()
                    break
                if key == ord("r"):
                    reader.reset()

            now = time.perf_counter()
            if now - last_report >= report_interval:
                packet = {
                    "name": name,
                    "type": "frame",
                    "fid": frame.fid,
                    "timestamp": frame.timestamp,
                    "actual_hz": frame.actual_hz,
                    "raw_shape": frame.raw_img.shape if frame.raw_img is not None else None,
                    "infer_shape": frame.infer_img.shape if frame.infer_img is not None else None,
                    "deformation_shape": frame.deformation.shape if frame.deformation is not None else None,
                    "shear_shape": frame.shear.shape if frame.shear is not None else None,
                    "depth_shape": frame.depth.shape if frame.depth is not None else None,
                    "force": frame.force,
                }
                if desc["profile"] and read_count > 0:
                    packet["read_ms_avg"] = 1000.0 * read_sum / read_count
                    packet["read_ms_max"] = 1000.0 * read_max
                    packet["timings"] = dict(reader.last_timings)
                    read_sum = 0.0
                    read_count = 0
                    read_max = 0.0
                queue_put_latest(out_queue, packet)
                last_report = now

    except KeyboardInterrupt:
        pass
    except Exception as e:
        queue_put_latest(out_queue, {"name": name, "type": "error", "error": repr(e)})
    finally:
        try:
            reader.close()
        except Exception:
            pass
        if cv2 is not None:
            cv2.destroyAllWindows()
        queue_put_latest(out_queue, {"name": name, "type": "status", "status": "stopped"})


def format_sensor_status(packet: Optional[dict]) -> str:
    if not packet:
        return "waiting"
    if packet.get("type") == "error":
        return f"ERROR {packet.get('error')}"
    if packet.get("type") == "status":
        return packet.get("status", "status")

    parts = [
        f"fid={packet.get('fid')}",
        f"hz={packet.get('actual_hz', 0.0):.2f}",
    ]
    if packet.get("raw_shape") is not None:
        parts.append(f"raw={packet['raw_shape']}")
    if packet.get("infer_shape") is not None:
        parts.append(f"infer={packet['infer_shape']}")
    if packet.get("deformation_shape") is not None:
        parts.append(f"defm={packet['deformation_shape']}")
    if packet.get("shear_shape") is not None:
        parts.append(f"shear={packet['shear_shape']}")
    if packet.get("depth_shape") is not None:
        parts.append(f"depth={packet['depth_shape']}")
    force = packet.get("force")
    if force is not None:
        fx, fy, fz, mx, my, mz = force
        parts.append(
            f"F=({fx:+.3f},{fy:+.3f},{fz:+.3f}) M=({mx:+.3f},{my:+.3f},{mz:+.3f})"
        )
    if packet.get("read_ms_avg") is not None:
        parts.append(f"read_ms_avg={packet['read_ms_avg']:.2f}")
        parts.append(f"read_ms_max={packet['read_ms_max']:.2f}")
    timings = packet.get("timings")
    if timings:
        timing_text = ",".join(f"{k}={v:.2f}" for k, v in sorted(timings.items()))
        parts.append(f"timings[{timing_text}]")
    return " ".join(parts)


def display_frame_in_worker(cv2, put_arrows_on_image, name: str, frame, canvases: Dict[str, np.ndarray]):
    if frame.raw_img is not None:
        cv2.imshow(f"{name}_raw", frame.raw_img)

    if frame.infer_img is not None:
        cv2.imshow(f"{name}_infer", frame.infer_img)

    deformation = frame.deformation
    if deformation is not None:
        key = f"{name}_deformation"
        h, w = deformation.shape[:2]
        if key not in canvases or canvases[key].shape[:2] != (h, w):
            canvases[key] = np.zeros((h, w, 3), np.uint8)
        else:
            canvases[key].fill(0)
        cv2.imshow(key, put_arrows_on_image(canvases[key], deformation, step=16, scale=20.0))

    shear = frame.shear
    if shear is not None:
        key = f"{name}_shear"
        h, w = shear.shape[:2]
        if key not in canvases or canvases[key].shape[:2] != (h, w):
            canvases[key] = np.zeros((h, w, 3), np.uint8)
        else:
            canvases[key].fill(0)
        cv2.imshow(key, put_arrows_on_image(canvases[key], shear, step=16, scale=20.0))

    if frame.depth is not None:
        cv2.imshow(f"{name}_depth", depth_to_u8(frame.depth, scale=100.0))


def build_sensor_descs(args) -> list:
    return [
        {
            "name": args.name0,
            "dev_id": args.dev0,
            "remote_addr": args.remote0,
            "pc_port": args.port0,
            "pc_host": args.pc_host,
            "target_hz": args.target_hz,
            "backend": args.backend,
            "enable_raw": not args.no_raw,
            "enable_infer": args.infer,
            "enable_deformation": args.defm,
            "enable_depth": args.depth,
            "enable_shear": args.shear,
            "enable_force": args.enable_force,
            "force_mode": args.force_mode,
            "show_fps": args.show_fps,
            "display": args.display,
            "report_interval": args.print_every,
            "profile": args.profile,
        },
        {
            "name": args.name1,
            "dev_id": args.dev1,
            "remote_addr": args.remote1,
            "pc_port": args.port1,
            "pc_host": args.pc_host,
            "target_hz": args.target_hz,
            "backend": args.backend,
            "enable_raw": not args.no_raw,
            "enable_infer": args.infer,
            "enable_deformation": args.defm,
            "enable_depth": args.depth,
            "enable_shear": args.shear,
            "enable_force": args.enable_force,
            "force_mode": args.force_mode,
            "show_fps": args.show_fps,
            "display": args.display,
            "report_interval": args.print_every,
            "profile": args.profile,
        },
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev0", type=str, default="0", help="Sensor 0 device index or serial")
    ap.add_argument("--dev1", type=str, default="2", help="Sensor 1 device index or serial")
    ap.add_argument("--name0", type=str, default="sensor_0")
    ap.add_argument("--name1", type=str, default="sensor_1")
    ap.add_argument("--remote0", type=str, default=DEFAULT_REMOTE_0)
    ap.add_argument("--remote1", type=str, default=DEFAULT_REMOTE_1)
    ap.add_argument("--pc_host", type=str, default=DEFAULT_PC_HOST)
    ap.add_argument("--port0", type=int, default=DEFAULT_PORT_0)
    ap.add_argument("--port1", type=int, default=DEFAULT_PORT_1)
    ap.add_argument("--backend", type=str, default="cuda", choices=["cpu", "cuda", "Flux", "flux"])
    ap.add_argument("--target_hz", type=float, default=90.0)
    ap.add_argument("--duration", type=float, default=0.0, help="Seconds to run, 0 means forever")
    ap.add_argument("--display", action="store_true", help="Show selected image channels")
    ap.add_argument("--print_every", type=float, default=1.0, help="Print status interval in seconds")
    ap.add_argument("--no_raw", action="store_true", help="Disable raw image")
    ap.add_argument("--infer", action="store_true", help="Read infer image")
    ap.add_argument("--defm", action="store_true", help="Read deformation flow")
    ap.add_argument("--depth", action="store_true", help="Read depth image")
    ap.add_argument("--shear", action="store_true", help="Read shear flow")
    ap.add_argument("--enable_force", action="store_true", help="Read Fx/Fy/Fz/Mx/My/Mz")
    ap.add_argument("--force_mode", type=str, default="pipeline", choices=["pipeline", "process"])
    ap.add_argument("--show_fps", action="store_true", help="Enable SDK FPS output in workers")
    ap.add_argument("--profile", action="store_true", help="Print average/max reader.read() time per worker")
    args = ap.parse_args()

    try:
        mp.set_start_method("spawn", force=True)
    except RuntimeError:
        pass

    stop_event = mp.Event()
    out_queue = mp.Queue(maxsize=8)
    out_queue.cancel_join_thread()

    procs = []
    for desc in build_sensor_descs(args):
        p = mp.Process(target=sensor_worker, args=(desc, out_queue, stop_event), name=desc["name"])
        p.start()
        procs.append(p)

    latest: Dict[str, dict] = {}
    start = time.perf_counter()
    last_print = 0.0

    print("[main] Started two sensor workers. Press Ctrl+C to stop.")
    if args.display:
        print("[main] Images are displayed inside sensor workers. Press q in a worker window to stop.")

    try:
        while any(p.is_alive() for p in procs):
            now = time.perf_counter()
            if args.duration > 0 and now - start >= args.duration:
                break

            try:
                packet = out_queue.get(timeout=0.05)
                latest[packet["name"]] = packet
            except queue.Empty:
                packet = None

            if now - last_print >= max(0.1, args.print_every):
                for name in (args.name0, args.name1):
                    print(f"[{name}] {format_sensor_status(latest.get(name))}")
                last_print = now

    except KeyboardInterrupt:
        print("\n[main] Stopping...")
    finally:
        stop_event.set()
        for p in procs:
            p.join(timeout=2.0)
            if p.is_alive():
                p.terminate()
                p.join(timeout=1.0)

        try:
            out_queue.close()
            out_queue.cancel_join_thread()
        except Exception:
            pass

        print("[main] Done.")


if __name__ == "__main__":
    main()
