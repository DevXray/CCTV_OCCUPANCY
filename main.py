"""CCTV Room Occupancy Monitoring - entry point (PHASE 0-6).

Contoh (Windows):
  py main.py --stage annotate-doors                 # annotator interaktif (jendela OpenCV)
  py main.py --stage preview-doors                  # render preview geometri ke outputs/ (tanpa GUI)
  py main.py --stage validate-doors                 # cek doors.json, tampilkan masalah
  py main.py --stage detect --model all            # PHASE 1: YOLO26n + YOLO26s (CPU)\n  py main.py --stage track | occupancy | evaluate | dashboard-html | viz-tracks | render-video   # PHASE 2-6
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

from src.detection_runner import benchmark_latency, run_detection
from src.detector import PersonDetector
from src.evaluator import bootstrap_diff, bootstrap_prf, load_gt, per_frame_counts, pr_sweep, rows_to_preds
from src.gt_sampler import classify_frames, door_masks, export_frames, sample_gt_frames, write_templates
from src.labeler_builder import build_labeler, pick_blind_subset
from src.model_comparison import build_report, disagreement_sheet, load_preds
from src.door_annotator import load_or_create, run_annotator
from src.door_config import load_doors, render_preview, scale_doors_to_frame, validate
from src.video_loader import read_frame_exact

log = logging.getLogger("main")
LATER: dict[str, str] = {}
NEW_STAGES = ["track", "occupancy", "evaluate", "dashboard-html", "dashboard-mobile", "build-crossing-labeler", "clips", "viz-tracks", "render-video"]


def load_config(path: str) -> dict:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Config tidak ditemukan: {p}")
    cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError(f"Config tidak valid: {p}")
    return cfg


def stage_preview(cfg: dict, args) -> None:
    doors_path = args.doors or cfg["doors"]["path"]
    dcfg = load_doors(doors_path)
    video = args.input or cfg["input"]["video"]
    idx = args.frame if args.frame is not None else dcfg.reference_frame_index
    frame = read_frame_exact(video, idx)
    out = Path(cfg["paths"]["output_dir"]) / "evaluations" / "door_preview.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), render_preview(frame, dcfg, float(cfg["doors"]["preview_scale"])))
    print(f"Preview ditulis: {out} (frame {idx})")
    stage_validate(cfg, args)


def stage_detect(cfg: dict, args) -> None:
    """PHASE 1: deteksi manusia YOLO26n / YOLO26s pada video. Hasil di-cache; tidak ada klaim akurasi tanpa GT."""
    dcfg = load_config("configs/detection.yaml")
    video = args.input or cfg["input"]["video"]
    out_root = Path(cfg["paths"]["output_dir"])
    tags = list(dcfg["models"]) if args.model == "all" else [args.model]
    for tag in tags:
        if tag not in dcfg["models"]:
            raise ValueError(f"Model '{tag}' tidak ada di configs/detection.yaml (tersedia: {sorted(dcfg['models'])})")
        det = PersonDetector(dcfg["models"][tag], dcfg["models_dir"], dcfg["conf_store"], dcfg["imgsz"],
                             args.device or dcfg["device"], dcfg["class_id"])
        max_frames = None if args.max_seconds is None else int(args.max_seconds * 12.0556)
        s = run_detection(video, det, tag, out_root, dcfg["batch_size"], max_frames=max_frames,
                          write_video=args.write_video, force=args.force)
        print(f"{tag}: {s.n_frames} frame, {s.n_detections} deteksi (conf>={s.conf_store}) | device={s.device} | "
              f"model {s.mean_inference_ms:.0f} ms inferensi/frame (+{s.mean_preprocess_ms + s.mean_postprocess_ms:.0f} ms pre/post) | "
              f"end-to-end {s.fps_end_to_end:.2f} FPS{' (dari cache)' if s.from_cache else ''}")
        if args.latency:
            frames = [f for _, f in __import__("src.video_loader", fromlist=["iter_frames"]).iter_frames(video, 600, 663, 1)]
            print(f"   latensi batch=1: {benchmark_latency(det, frames)}")


def stage_compare(cfg: dict, args) -> None:
    dcfg = load_config("configs/detection.yaml")
    doors = load_doors(args.doors or cfg["doors"]["path"])
    video = args.input or cfg["input"]["video"]
    from src.video_loader import probe_video
    info = probe_video(video)
    if (info.width, info.height) != (doors.frame_width, doors.frame_height):
        if not args.scale_doors_to_input:
            raise ValueError(f"ukuran video {info.width}x{info.height} berbeda dari geometri pintu "
                             f"{doors.frame_width}x{doors.frame_height}; gunakan --scale-doors-to-input hanya untuk kamera yang sama")
        doors = scale_doors_to_frame(doors, info.width, info.height, video)
    out_root = Path(cfg["paths"]["output_dir"])
    rep = build_report(out_root, doors, info.width, info.height, dcfg["conf_report"], dcfg["iou_match"])
    for tag in ("yolo26n", "yolo26s"):
        r = rep[tag]; t = r["timing"]
        print(f"{tag}: deteksi(conf>={rep['conf_report']})={r['detections']} frame-berorang={r['frames_with_person']} mean_conf={r['mean_conf']:.3f} | "
              f"{t['device']} {t['mean_inference_ms']:.0f} ms/frame inferensi, {t['fps_end_to_end']:.1f} FPS end-to-end")
    print("kesepakatan:", rep["agreement"])
    for d, v in rep["agreement_per_door"].items():
        print(f"  {d}: n-deteksi={rep['yolo26n']['door_detections'][d]} s-deteksi={rep['yolo26s']['door_detections'][d]} | {v}")
    sheet = disagreement_sheet(video, out_root)
    print("lembar kasus tidak sepakat:", sheet)


def stage_sample_gt(cfg: dict, args) -> None:
    dcfg = load_config("configs/detection.yaml")
    doors = load_doors(args.doors or cfg["doors"]["path"])
    video = args.input or cfg["input"]["video"]
    from src.video_loader import probe_video
    info = probe_video(video)
    out_root = Path(cfg["paths"]["output_dir"])
    pn, sn, _ = load_preds(out_root, "yolo26n")
    ps, ss, _ = load_preds(out_root, "yolo26s")
    cand = classify_frames(pn, ps, door_masks(doors, info.width, info.height), min(sn["n_frames"], ss["n_frames"]),
                           dcfg["conf_report"], dcfg["conf_store"], dcfg["iou_match"])
    print("kandidat per strata:", {k: len(v) for k, v in cand.items()})
    sel = sample_gt_frames(cand, info.fps, args.gt_total)
    gdir = Path(args.gt_dir)
    wrote = write_templates(sel, gdir / "detection_gt_frames.csv", gdir / "detection_gt.csv", overwrite=args.force)
    if not wrote:
        print("Template GT sudah ada dan TIDAK ditimpa (pakai --force untuk menimpa). Memakai daftar frame yang ada.")
    else:
        cnt: dict[str, int] = {}
        for r in sel:
            cnt[r["stratum"]] = cnt.get(r["stratum"], 0) + 1
        print(f"{len(sel)} frame dipilih {cnt}")
    stage_build_labeler(cfg, args)


def stage_build_labeler(cfg: dict, args) -> None:
    """Rakit outputs/labeler/ (HTML+CSS+JS+data+frame). Label yang sudah ada di CSV ikut dimuat (tidak hilang)."""
    dcfg = load_config("configs/detection.yaml")
    doors = load_doors(args.doors or cfg["doors"]["path"])
    video = args.input or cfg["input"]["video"]
    from src.video_loader import probe_video
    info = probe_video(video)
    out_root = Path(cfg["paths"]["output_dir"])
    pn, _, _ = load_preds(out_root, "yolo26n")
    ps, _, _ = load_preds(out_root, "yolo26s")
    gdir = Path(args.gt_dir)
    html = build_labeler(video, gdir / "detection_gt_frames.csv", gdir / "detection_gt.csv", out_root / "labeler", pn, ps,
                         doors, info.fps, dcfg["conf_report"])
    print(f"Alat pelabelan: {html}\n  Buka file itu di browser (Chrome/Edge). Folder berisi gambar orang: jangan dibagikan.\n"
          f"  Setelah selesai: Ekspor CSV, taruh detection_gt.csv dan detection_gt_frames.csv di data/ground_truth/.")


def stage_sample_gt_blind(cfg: dict, args) -> None:
    """Audit buta: subset dari frame GT yang sudah ada, dilabeli TANPA proposal di alat terpisah (outputs/labeler_blind)."""
    import csv as _csv
    from src.video_loader import probe_video
    src = Path(args.gt_dir) / "detection_gt_frames.csv"
    bdir = Path("data/ground_truth_blind")
    out_root = Path(cfg["paths"]["output_dir"])
    video = args.input or cfg["input"]["video"]
    info = probe_video(video)
    doors = load_doors(args.doors or cfg["doors"]["path"])
    dcfg = load_config("configs/detection.yaml")
    fcsv, gcsv = bdir / "detection_gt_frames.csv", bdir / "detection_gt.csv"
    if fcsv.is_file() and not args.force:
        print(f"Daftar frame audit buta sudah ada dan TIDAK ditimpa: {fcsv}")
    else:
        sel = pick_blind_subset(src, args.blind_per_stratum)
        bdir.mkdir(parents=True, exist_ok=True)
        with fcsv.open("w", newline="", encoding="utf-8") as f:
            w = _csv.writer(f)
            w.writerow(["frame_idx", "stratum", "status", "labeling_mode"])
            for r in sel:
                w.writerow([r["frame_idx"], r["stratum"], "pending", ""])
        gcsv.write_text("frame_idx,x1,y1,x2,y2,label,attrs,source\n", encoding="utf-8")
        cnt: dict[str, int] = {}
        for r in sel:
            cnt[r["stratum"]] = cnt.get(r["stratum"], 0) + 1
        print(f"{len(sel)} frame audit buta dipilih {cnt}")
    html = build_labeler(video, fcsv, None, out_root / "labeler_blind", {}, {}, doors, info.fps, dcfg["conf_report"], blind=True)
    print(f"Alat AUDIT BUTA: {html}\n  Tanpa proposal. Ekspor akan bernama detection_gt_blind.csv dan detection_gt_frames_blind.csv.")


def stage_eval_detection(cfg: dict, args) -> None:
    """Precision/Recall/F1 YOLO26n vs YOLO26s terhadap GT manual. Hanya frame berstatus `done`.
    Dengan sampel kecil, selisih model dilaporkan dengan interval bootstrap 95% (berpasangan, frame yang sama)."""
    import json
    from src.gt_sampler import box_door_overlap, door_masks
    from src.video_loader import probe_video
    dcfg = load_config("configs/detection.yaml")
    doors = load_doors(args.doors or cfg["doors"]["path"])
    info = probe_video(args.input or cfg["input"]["video"])
    out_root = Path(cfg["paths"]["output_dir"])
    gdir = Path(args.gt_dir)
    gt, done = load_gt(gdir / "detection_gt.csv", gdir / "detection_gt_frames.csv")
    if not done:
        raise ValueError("Belum ada frame berstatus 'done' di detection_gt_frames.csv. Labeli dulu (--stage build-labeler).")
    conf, iou = dcfg["conf_report"], dcfg["iou_match"]
    masks = door_masks(doors, info.width, info.height)
    preds = {t: rows_to_preds(load_preds(out_root, t)[2]) for t in ("yolo26n", "yolo26s")}
    n_boxes = sum(len(v[0]) for v in gt.values())
    rep = {"frames_labeled": len(done), "gt_person_boxes": n_boxes, "conf_report": conf, "iou_match": iou,
           "caveat": "Frame dipilih bertingkat dari keluaran model (bukan sampel acak seragam): angka menggambarkan sampel ini, "
                     "bukan seluruh video. Interval bootstrap meresample frame; frame hampir identik tidak dihitung independen.",
           "models": {}, "paired_difference_n_minus_s": None, "per_door": {}, "sweep": {}}
    counts = {}
    for t, p in preds.items():
        counts[t] = per_frame_counts(p, gt, done, conf, iou)
        rep["models"][t] = bootstrap_prf(counts[t])
        rep["sweep"][t] = pr_sweep(p, gt, done, [0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50, 0.60], iou)
    rep["paired_difference_n_minus_s"] = bootstrap_diff(counts["yolo26n"], counts["yolo26s"])
    for did, mk in masks.items():
        def region(b, mk=mk):
            return np.array([box_door_overlap(x, {did: mk})[did] >= 0.15 for x in b], dtype=bool)
        rep["per_door"][did] = {t: per_frame_counts(p, gt, done, conf, iou, region).sum(axis=0).tolist() for t, p in preds.items()}
        rep["per_door"][did]["keterangan"] = "[TP, FP, FN] pada box yang tumpang tindih >=15% dengan poligon pintu; jumlah kecil: jangan disimpulkan"
    ev = out_root / "evaluations"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "phase1_detection_metrics.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=float), encoding="utf-8")
    print(f"GT: {len(done)} frame, {n_boxes} orang | conf>={conf}, IoU>={iou}")
    for t, r in rep["models"].items():
        print(f"{t}: " + "  ".join(f"{k}={v['value']:.3f} [{v['ci95_low']:.3f}, {v['ci95_high']:.3f}]" for k, v in r.items()))
    for k, v in rep["paired_difference_n_minus_s"].items():
        print(f"  selisih n-s {k}: {v['diff']:+.3f} [{v['ci95_low']:+.3f}, {v['ci95_high']:+.3f}] -> {'terbedakan' if v['distinguishable'] else 'TIDAK terbedakan dari kebetulan'}")
    print(f"ditulis: {ev / 'phase1_detection_metrics.json'}")


def stage_validate(cfg: dict, args) -> None:
    dcfg = load_doors(args.doors or cfg["doors"]["path"])
    v = cfg.get("validation", {})
    issues = validate(dcfg, v.get("line_zone_tol_px", 15.0), v.get("max_zone_overlap", 0.2))
    print(f"{'Pintu':5s} {'room':8s} {'visibility':18s} geometri validated enabled  sumber")
    for d in dcfg.doors:
        print(f"{d.door_id:5s} {d.room_id:8s} {d.visibility:18s} {'lengkap' if d.geometry_complete() else 'BELUM ':7s}  "
              f"{str(d.validated):9s} {str(d.enabled):7s} {d.geometry_source}")
    for i in issues:
        print(i)
    if not issues:
        print("Tidak ada masalah.")
    if any(i.level == "ERROR" for i in issues):
        raise ValueError("doors.json memiliki ERROR")


def main() -> int:
    ap = argparse.ArgumentParser(description="CCTV Room Occupancy Monitoring (PHASE 0)")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--input", default=None, help="video (default dari config)")
    ap.add_argument("--output-dir", default=None, help="folder keluaran/cache terpisah untuk eksperimen video")
    ap.add_argument("--source-video-id", default=None, help="ID sumber video (default: nama file input)")
    ap.add_argument("--scale-doors-to-input", action="store_true", help="skala koordinat pintu ke resolusi input; hanya untuk kamera yang sama")
    ap.add_argument("--active-doors", nargs="+", default=None, help="occupancy: batasi crossing ke ID pintu yang disebut, mis. D3")
    ap.add_argument("--infer-occluded-doors", nargs="+", default=None, help="occupancy: inferensi eksperimen dari inside_zone untuk pintu tanpa geometri lengkap")
    ap.add_argument("--doors", default=None, help="path doors.json (default dari config)")
    ap.add_argument("--stage", required=True,
                    choices=["annotate-doors", "preview-doors", "validate-doors", "detect", "compare-models", "sample-gt", "build-labeler", "eval-detection", "sample-gt-blind", *NEW_STAGES])
    ap.add_argument("--gt-total", type=int, default=120, help="sample-gt: jumlah frame")
    ap.add_argument("--gt-dir", default="data/ground_truth", help="folder CSV ground truth deteksi")
    ap.add_argument("--blind-per-stratum", type=int, default=8, help="sample-gt-blind: frame per strata")
    ap.add_argument("--model", default="all", help="detect: yolo26n | yolo26s | all")
    ap.add_argument("--device", default=None, help="auto | cpu | cuda:0")
    ap.add_argument("--max-seconds", type=float, default=None, help="detect: batasi durasi (uji cepat)")
    ap.add_argument("--write-video", action="store_true", help="detect: tulis video anotasi")
    ap.add_argument("--force", action="store_true", help="detect: abaikan cache")
    ap.add_argument("--latency", action="store_true", help="detect: ukur latensi batch=1")
    ap.add_argument("--frame", type=int, default=None, help="indeks frame referensi")
    ap.add_argument("--run", default="yolo26s_bytetrack", help="dashboard-html/viz-tracks: run_id")
    ap.add_argument("--max-frames", type=int, default=None, help="render-video: batasi jumlah frame")
    ap.add_argument("--reset", action="store_true", help="annotate-doors: mulai dari doors.json kosong (yang lama di-backup)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        if args.stage in LATER:
            log.error("Stage '%s' belum diimplementasikan (dikerjakan di %s).", args.stage, LATER[args.stage])
            return 2
        cfg = load_config(args.config)
        if args.output_dir:
            cfg["paths"]["output_dir"] = args.output_dir
        if args.stage == "annotate-doors":
            run_annotator(args.input or cfg["input"]["video"], args.doors or cfg["doors"]["path"],
                          args.frame if args.frame is not None else cfg["doors"]["reference_frame_index"],
                          float(cfg["doors"]["preview_scale"]), args.reset)
        elif args.stage == "preview-doors":
            stage_preview(cfg, args)
        elif args.stage == "detect":
            stage_detect(cfg, args)
        elif args.stage == "compare-models":
            stage_compare(cfg, args)
        elif args.stage == "sample-gt":
            stage_sample_gt(cfg, args)
        elif args.stage == "build-labeler":
            stage_build_labeler(cfg, args)
        elif args.stage == "eval-detection":
            stage_eval_detection(cfg, args)
        elif args.stage == "sample-gt-blind":
            stage_sample_gt_blind(cfg, args)
        elif args.stage in NEW_STAGES:
            from src.stages_phase2 import run_stage
            run_stage(args.stage, cfg, args)
        else:
            stage_validate(cfg, args)
    except (FileNotFoundError, NotADirectoryError, ValueError, RuntimeError, IndexError) as e:
        log.error("%s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
