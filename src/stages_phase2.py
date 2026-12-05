"""Stage PHASE 2-6 untuk main.py: track, occupancy, evaluate, dashboard-html, viz-tracks, render-video."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2

from src.crossing_eval import evaluate_crossing, load_crossing_gt, occupancy_mae, review_sheet, write_templates
from src.dashboard_html import export
from src.door_config import load_doors
from src.pipeline import load_yaml, run_model, track_only
from src.video_loader import probe_video
from src.visualizer import draw_tracks_on_frame, render_annotated_video

TAGS = ("yolo26n", "yolo26s")


def _tags(args) -> tuple[str, ...]:
    return TAGS if args.model == "all" else (args.model,)


def _read_rows(tag: str, output_dir: Path) -> list[dict]:
    with (output_dir / "tracking" / tag / "tracks.csv").open(newline="", encoding="utf-8") as f:
        return [{k: (int(v) if k in ("frame_idx", "track_id") else float(v)) for k, v in r.items()} for r in csv.DictReader(f)]


def _read_events(tag: str, output_dir: Path) -> list[dict]:
    with (output_dir / "events" / f"{tag}_events.csv").open(newline="", encoding="utf-8") as f:
        out = []
        for r in csv.DictReader(f):
            for k in ("frame_idx", "local_track_id", "n_before", "n_after", "anchor_clipped"):
                r[k] = int(r[k])
            for k in ("timestamp_video_sec", "confidence"):
                r[k] = float(r[k])
            r["direction_hint"] = r["direction_hint"] or None
            out.append(r)
        return out


def run_stage(stage: str, cfg: dict, args) -> None:
    output_dir = Path(cfg["paths"]["output_dir"])
    video_path = args.input
    video_info = probe_video(video_path) if video_path else None
    source_video_id = args.source_video_id or (video_info.video_id if video_info else "set1")
    run_suffix = "" if source_video_id == "set1" else f"_{source_video_id}"
    doors_path = args.doors or cfg["doors"]["path"]
    if stage == "track":
        for t in _tags(args):
            rows = track_only(t, output_dir=output_dir)
            print(f"{t}: {len(rows)} observasi, {len({r['track_id'] for r in rows})} track -> {output_dir / 'tracking' / t / 'tracks.csv'}")
    elif stage == "occupancy":
        for t in _tags(args):
            r = run_model(t, source_video_id=source_video_id, run_suffix=run_suffix, output_dir=output_dir,
                          video_path=video_path, doors_path=doors_path, scale_doors=args.scale_doors_to_input,
                          active_doors=tuple(args.active_doors) if args.active_doors else None,
                          infer_occluded_doors=tuple(args.infer_occluded_doors or ()))
            ev, om = r["events"], r["om"]
            print(f"\n== {r['run_id']} ==  track {r['results']['n_tracks']}  event {len(ev)}")
            for k, v in sorted(r["results"]["events_by_door_direction"].items()):
                print(f"  {k}: {v}")
            for s in om.snapshot():
                print(f"  {s['room_id']}: IN {s['total_in']}  OUT {s['total_out']}  estimasi {s['current_occupancy']}")
            if om.alerts:
                print(f"  PERINGATAN: {len(om.alerts)} okupansi negatif (okupansi awal belum diatur? lihat configs/occupancy.yaml)")
            print("  Catatan: ini keluaran sistem tanpa ground truth, bukan akurasi.")
    elif stage == "evaluate":
        ccfg = load_yaml("configs/crossing.yaml")
        ocfg = load_yaml("configs/occupancy.yaml")
        gt_dir = Path(args.gt_dir)
        write_templates(gt_dir)
        gt_path = gt_dir / "crossing_gt.csv"
        doors = load_doors(doors_path)
        for t in _tags(args):
            ev = _read_events(t, output_dir)
            review_sheet(ev, output_dir / "evaluations" / f"crossing_review_sheet_{t}.csv")
            if not gt_path.is_file():
                print(f"{t}: ground truth perlintasan belum ada ({gt_path}). Lembar tinjauan: {output_dir / 'evaluations' / f'crossing_review_sheet_{t}.csv'}. Tidak ada metrik yang dihitung.")
                continue
            gt = load_crossing_gt(gt_path)
            rep = evaluate_crossing(ev, gt, ccfg["gt_match_tolerance_sec"], [d.door_id for d in doors.doors])
            rep["occupancy"] = occupancy_mae(ev, gt, {d.door_id: d.room_id for d in doors.doors}, {k: int(v) for k, v in ocfg["initial_occupancy"].items()},
                                             json.loads((output_dir / "evaluations" / f"phase2_5_{t}.json").read_text(encoding="utf-8"))["n_frames"] / ccfg["fps"])
            (output_dir / "evaluations" / f"phase6_crossing_{t}.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{t}: evaluasi -> {output_dir / 'evaluations' / f'phase6_crossing_{t}.json'}")
            for d, m in rep["per_door"].items():
                print(f"  {d}: pred {m['n_pred_counted']} gt {m['n_gt_counted']} P {m['event_precision']:.2f} R {m['event_recall']:.2f} F1 {m['event_f1']:.2f}")
    elif stage == "dashboard-html":
        p = export("database/occupancy.db", args.run, str(output_dir / "dashboard.html"))
        print(f"Dashboard statis: {p}  (buka di browser). Versi Streamlit: py -m streamlit run dashboard/app.py")
    elif stage == "dashboard-mobile":
        from src.dashboard_mobile import export as export_mobile
        p = export_mobile("database/occupancy.db", args.run, str(output_dir / "kostguard.html"))
        print(f"Dashboard KostGuard (mobile): {p}  (buka di browser; lebar ponsel ideal)")
    elif stage == "clips":
        from src.event_recorder import record_event_clips
        tag = args.run.split("_")[0]
        video = args.input or cfg["input"]["video"]
        if not Path(video).is_file():
            raise FileNotFoundError(f"video tidak ada: {video} (taruh set1.mp4 di data/input/ atau pakai --input)")
        pts_p = Path("data/input") / f"{source_video_id}_pts.csv"
        pts = [float(r["pts_sec"]) for r in csv.DictReader(open(pts_p, encoding="utf-8"))] if pts_p.is_file() else None
        paths = record_event_clips(video, _read_rows(tag, output_dir), _read_events(tag, output_dir), load_doors(doors_path), pts, str(output_dir / "events" / "clips" / tag))
        print(f"{len(paths)} klip -> {output_dir / 'events' / 'clips' / tag}/")
    elif stage == "build-crossing-labeler":
        from src.crossing_labeler_builder import build_labeler
        ccfg = load_yaml("configs/crossing.yaml")
        p = build_labeler(doors_path, ccfg["fps"], str(output_dir / "events" / f"{args.run.split('_')[0]}_events.csv"),
                  str(output_dir / "crossing_labeler" / "crossing_labeler.html"), str(Path("data/input") / f"{source_video_id}_pts.csv"))
        print(f"Alat pelabelan perlintasan: {p}  (buka di Chrome/Edge, pilih set1.mp4)")
    elif stage == "viz-tracks":
        tag = args.run.split("_")[0]
        doors = load_doors(doors_path)
        ref = Path("data/reference/frame_1101_clean.png") if video_path is None else Path()
        frame = cv2.imread(str(ref)) if ref.is_file() else None
        if frame is None:
            from src.video_loader import read_frame_exact
            frame = read_frame_exact(video_path or cfg["input"]["video"], args.frame if args.frame is not None else doors.reference_frame_index)
        out = output_dir / "tracking" / f"trajectories_{tag}.png"
        cv2.imwrite(str(out), draw_tracks_on_frame(frame, _read_rows(tag, output_dir), _read_events(tag, output_dir), doors, float(cfg["doors"]["preview_scale"])))
        print(f"Visualisasi lintasan: {out}")
    elif stage == "render-video":
        tag = args.run.split("_")[0]
        video = video_path or cfg["input"]["video"]
        if not Path(video).is_file():
            raise FileNotFoundError(f"video tidak ada: {video} (taruh set1.mp4 di data/input/)")
        out = output_dir / "annotated_videos" / f"{tag}_tracking.mp4"
        n = render_annotated_video(video, _read_rows(tag, output_dir), _read_events(tag, output_dir), load_doors(doors_path), out, max_frames=args.max_frames)
        print(f"Video beranotasi: {out} ({n} frame)")
