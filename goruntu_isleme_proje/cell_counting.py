"""Classical image-processing pipeline for Fluo-N2DH-GOWT1 cell counting.

The workflow is deliberately split into development/validation and locked-test
stages. Test annotations are not read before test_predictions_locked.csv has
been written. All paths are relative to the project directory by default.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import random
import re
import subprocess
import time
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import tifffile
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.segmentation import watershed

DATASET_NAME = "Fluo-N2DH-GOWT1"
TRAINING_URL = "https://data.celltrackingchallenge.net/training-datasets/Fluo-N2DH-GOWT1.zip"
DEFAULT_DATA_DIR = Path("data") / DATASET_NAME
RESULTS_DIR = Path("results")

BASELINE_CONFIG: dict[str, Any] = {
    "name": "Baseline-Otsu-CC",
    "intensity": "none",
    "filter": "none",
    "segmentation": "otsu",
    "fixed_threshold": 120,
    "adaptive_block_size": 51,
    "adaptive_C": 3,
    "morphology": [],
    "watershed": False,
    "min_area": 20,
    "max_area": 0,
    "peak_min_distance": 8,
    "peak_threshold_abs": 3.0,
}

EXPERIMENTS: list[dict[str, Any]] = [
    {"id": "E01", "name": "Orijinal + Otsu", "intensity": "none", "filter": "none", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E02", "name": "Contrast stretching + Otsu", "intensity": "contrast", "filter": "none", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E03", "name": "Histogram equalization + Otsu", "intensity": "equalize", "filter": "none", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E04", "name": "CLAHE + Otsu", "intensity": "clahe", "filter": "none", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E05", "name": "Gaussian 3x3 + Otsu", "intensity": "none", "filter": "gaussian3", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E06", "name": "Gaussian 5x5 + Otsu", "intensity": "none", "filter": "gaussian5", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E07", "name": "Median 3x3 + Otsu", "intensity": "none", "filter": "median3", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E08", "name": "Keskinleştirme + Otsu", "intensity": "none", "filter": "sharpen", "segmentation": "otsu", "morphology": [], "watershed": False},
    {"id": "E09", "name": "Sabit eşikleme (120)", "intensity": "none", "filter": "none", "segmentation": "fixed", "morphology": [], "watershed": False},
    {"id": "E10", "name": "Adaptif eşikleme", "intensity": "none", "filter": "none", "segmentation": "adaptive", "morphology": [], "watershed": False},
    {"id": "E11", "name": "CLAHE + Gaussian + Opening 3", "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu", "morphology": [{"op": "opening", "size": 3}], "watershed": False},
    {"id": "E12", "name": "Closing 3 -> Opening 3", "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu", "morphology": [{"op": "closing", "size": 3}, {"op": "opening", "size": 3}], "watershed": False},
    {"id": "E13", "name": "Erosion 3 -> Dilation 3", "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu", "morphology": [{"op": "erosion", "size": 3}, {"op": "dilation", "size": 3}], "watershed": False},
    {"id": "E14", "name": "Dilation 3 -> Erosion 3", "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu", "morphology": [{"op": "dilation", "size": 3}, {"op": "erosion", "size": 3}], "watershed": False},
    {"id": "E15", "name": "Opening 5 -> Closing 5", "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu", "morphology": [{"op": "opening", "size": 5}, {"op": "closing", "size": 5}], "watershed": False},
    {"id": "E16", "name": "CLAHE + watershed", "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu", "morphology": [{"op": "opening", "size": 3}, {"op": "closing", "size": 5}], "watershed": True},
]

PIPELINES: dict[str, dict[str, Any]] = {
    "Pipeline A": {
        "name": "Pipeline A - CLAHE / Gaussian / Otsu / CC",
        "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu",
        "fixed_threshold": 120, "adaptive_block_size": 51, "adaptive_C": 3,
        "morphology": [{"op": "opening", "size": 3}], "watershed": False,
        "min_area": 20, "max_area": 0, "peak_min_distance": 8, "peak_threshold_abs": 3.0,
    },
    "Pipeline B": {
        "name": "Pipeline B - Contrast / Median / Adaptive / Morphology",
        "intensity": "contrast", "filter": "median3", "segmentation": "adaptive",
        "fixed_threshold": 120, "adaptive_block_size": 51, "adaptive_C": 3,
        "morphology": [{"op": "closing", "size": 5}, {"op": "opening", "size": 3}],
        "watershed": False, "min_area": 20, "max_area": 0,
        "peak_min_distance": 8, "peak_threshold_abs": 3.0,
    },
    "Pipeline C": {
        "name": "Pipeline C - CLAHE / Gaussian / Otsu / Opening5-Closing5",
        "intensity": "clahe", "filter": "gaussian3", "segmentation": "otsu",
        "fixed_threshold": 120, "adaptive_block_size": 51, "adaptive_C": 3,
        "morphology": [{"op": "opening", "size": 5}, {"op": "closing", "size": 5}],
        "watershed": False, "min_area": 20, "max_area": 0,
        "peak_min_distance": 8, "peak_threshold_abs": 3.0,
    },
}


@dataclass
class DatasetPaths:
    root: Path
    seq01: Path
    seq02: Path
    gt01_tra: Path
    gt02_tra: Path


def ensure_dataset(data_dir: Path = DEFAULT_DATA_DIR) -> DatasetPaths:
    """Return an existing extracted dataset or download/extract the official archive.

    Extraction is staged through a temporary archive, verified as a ZIP, and only
    then unpacked. Existing valid local data are reused without a network request.
    """
    data_dir = Path(data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    archive = data_dir.parent / f"{DATASET_NAME}.zip"

    def find_sequence(name: str) -> Path:
        candidates = [p for p in data_dir.rglob(name) if p.is_dir()]
        for candidate in candidates:
            if list(candidate.glob("t*.tif")) or list(candidate.glob("t*.tiff")):
                return candidate
        raise FileNotFoundError(f"{name} görüntü klasörü bulunamadı: {data_dir}")

    def find_tra(name: str, seq_dir: Path) -> Path:
        direct = seq_dir.parent / f"{name}_GT" / "TRA"
        if direct.is_dir():
            return direct
        candidates = [p / "TRA" for p in data_dir.rglob(f"{name}_GT") if p.is_dir()]
        for candidate in candidates:
            if candidate.is_dir():
                return candidate
        raise FileNotFoundError(f"{name}_GT/TRA anotasyon klasörü bulunamadı: {data_dir}")

    def locate_existing() -> DatasetPaths | None:
        try:
            seq01, seq02 = find_sequence("01"), find_sequence("02")
            gt01, gt02 = find_tra("01", seq01), find_tra("02", seq02)
            return DatasetPaths(data_dir, seq01, seq02, gt01, gt02)
        except FileNotFoundError:
            return None

    existing = locate_existing()
    if existing is not None:
        return existing

    if not archive.exists():
        import shutil
        from urllib.error import URLError

        temporary_archive = archive.with_suffix(archive.suffix + ".part")
        if temporary_archive.exists():
            temporary_archive.unlink()
        print(f"Resmî eğitim arşivi indiriliyor: {TRAINING_URL}")
        try:
            request = urllib.request.Request(
                TRAINING_URL,
                headers={"User-Agent": "Mozilla/5.0 (compatible; CellCountingCourseProject/1.0)"},
            )
            with urllib.request.urlopen(request, timeout=90) as response, temporary_archive.open("wb") as output:
                total = int(response.headers.get("Content-Length", "0") or 0)
                downloaded = 0
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        print(f"\rİndirilen: {downloaded / total:.0%}", end="", flush=True)
            if total and downloaded != total:
                raise RuntimeError(f"Arşiv eksik indirildi ({downloaded}/{total} bayt).")
            temporary_archive.replace(archive)
            print("\nİndirme tamamlandı.")
        except Exception as exc:
            if temporary_archive.exists():
                temporary_archive.unlink()
            raise RuntimeError(
                "Resmî Cell Tracking Challenge eğitim arşivi indirilemedi. "
                "İnternet bağlantısını kontrol edin veya arşivi README'deki resmî bağlantıdan "
                f"indirip {archive} konumuna yerleştirin. Ayrıntı: {exc}"
            ) from exc

    try:
        with zipfile.ZipFile(archive) as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise RuntimeError(f"ZIP bütünlük denetimi başarısız: {bad_member}")
            destination = data_dir.resolve()
            for member in zf.infolist():
                target = (destination / member.filename).resolve()
                if target != destination and destination not in target.parents:
                    raise RuntimeError(f"Güvenli olmayan ZIP yolu reddedildi: {member.filename}")
            zf.extractall(data_dir)
    except zipfile.BadZipFile as exc:
        raise RuntimeError("Veri seti arşivi geçerli bir ZIP dosyası değil.") from exc

    result = locate_existing()
    if result is None:
        raise FileNotFoundError(
            "Arşiv açıldı ancak 01/02 sekans görüntüleri veya GT/TRA klasörleri bulunamadı. "
            "İndirilen eğitim ZIP'inin içeriğini kontrol edin."
        )
    return result


def frame_number(path: Path) -> int:
    match = re.search(r"(\d+)(?=\.tiff?$)", path.name, flags=re.IGNORECASE)
    if not match:
        raise ValueError(f"Dosya adından kare numarası çıkarılamadı: {path.name}")
    return int(match.group(1))


def image_files(sequence_dir: Path) -> list[Path]:
    files = list(sequence_dir.glob("t*.tif")) + list(sequence_dir.glob("t*.tiff"))
    return sorted(files, key=frame_number)


def gt_file(tra_dir: Path, index: int) -> Path:
    candidates = [tra_dir / f"man_track{index:03d}.tif", tra_dir / f"man_track{index:03d}.tiff"]
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


def _read_tiff_unchanged(path: Path) -> np.ndarray:
    """Read a TIFF without requiring the optional imagecodecs Python package.

    OpenCV's bundled/libtiff reader handles the LZW-compressed TIFF files in
    the official archive and preserves uint16 tracking labels. tifffile remains
    an optional fallback for other TIFF variants.
    """
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        try:
            image = tifffile.imread(path)
        except Exception as exc:
            raise RuntimeError(f"TIFF dosyası okunamadı: {path}. Ayrıntı: {exc}") from exc
    image = np.asarray(image)
    image = np.squeeze(image)
    if image.ndim != 2:
        raise ValueError(f"Beklenen 2B gri-seviye görüntü; alınan şekil {image.shape}: {path}")
    return image


def read_gray(path: Path) -> np.ndarray:
    return _read_tiff_unchanged(path)


def reference_count(tra_dir: Path, index: int) -> int:
    path = gt_file(tra_dir, index)
    if not path.exists():
        raise FileNotFoundError(f"{index:03d} karesinin takip anotasyonu yok: {path}")
    labels = _read_tiff_unchanged(path)
    ids = np.unique(labels)
    return int(np.count_nonzero(ids > 0))


def choose_development_validation(indices: list[int], seed: int,
                                  development_n: int = 10, validation_n: int = 5,
                                  minimum_gap: int = 5) -> tuple[list[int], list[int]]:
    """Select disjoint sets, with at least minimum_gap unselected frame indices between sets."""
    if len(indices) < development_n + validation_n:
        raise ValueError("Geliştirme/doğrulama seçimi için yeterli anotasyonlu kare yok.")
    rng = np.random.default_rng(seed)
    ids = np.array(sorted(set(indices)), dtype=int)
    min_distance = minimum_gap + 1  # five intervening frames => index distance >= 6
    for _ in range(100_000):
        val = rng.choice(ids, size=validation_n, replace=False)
        eligible = np.array([x for x in ids if np.min(np.abs(val - x)) >= min_distance], dtype=int)
        if len(eligible) >= development_n:
            dev = rng.choice(eligible, size=development_n, replace=False)
            return sorted(map(int, dev)), sorted(map(int, val))
    # Deterministic fallback: walk seeded cyclic permutations instead of choosing
    # new data or relaxing the temporal-separation rule.
    permuted = list(map(int, rng.permutation(ids)))
    for shift in range(len(permuted)):
        ordered = permuted[shift:] + permuted[:shift]
        val = np.array(ordered[:validation_n], dtype=int)
        eligible = np.array([x for x in ids if np.min(np.abs(val - x)) >= min_distance], dtype=int)
        if len(eligible) >= development_n:
            dev = rng.choice(eligible, size=development_n, replace=False)
            return sorted(map(int, dev)), sorted(map(int, val))
    raise RuntimeError("Aynı seed ile geliştirme/doğrulama ayrımı oluşturulamadı; veri indekslerini kontrol edin.")


def choose_test_blocks(indices: list[int], seed: int, block_len: int = 5,
                       block_count: int = 3, minimum_gap: int = 5) -> list[list[int]]:
    """Choose disjoint sequential blocks with at least minimum_gap unused frames between blocks."""
    valid = set(map(int, indices))
    candidates = [s for s in sorted(valid) if all((s + k) in valid for k in range(block_len))]
    if len(candidates) < block_count:
        raise ValueError("Test için yeterli ardışık beş karelik blok bulunamadı.")
    # Use the exact assignment seed for every random split (development, validation, test).
    rng = np.random.default_rng(seed)
    min_start_distance = block_len + minimum_gap
    for _ in range(100_000):
        starts = sorted(map(int, rng.choice(candidates, size=block_count, replace=False)))
        if all(starts[i + 1] - starts[i] >= min_start_distance for i in range(len(starts) - 1)):
            return [[s + k for k in range(block_len)] for s in starts]
    raise RuntimeError("Aynı seed ile üç ayrık test bloğu seçilemedi.")


def build_selection(paths: DatasetPaths, student_last5: str, output_dir: Path = RESULTS_DIR) -> pd.DataFrame:
    if not re.fullmatch(r"\d{5}", str(student_last5)):
        raise ValueError("Öğrenci numarasının son beş hanesi beş rakam olarak girilmelidir.")
    seed = int(student_last5) + 2026
    seq01_files = {frame_number(p): p for p in image_files(paths.seq01)}
    seq02_files = {frame_number(p): p for p in image_files(paths.seq02)}
    # Development/validation require a matching reference annotation.
    seq01_valid = sorted(i for i in seq01_files if gt_file(paths.gt01_tra, i).exists())
    dev, val = choose_development_validation(seq01_valid, seed)
    # Test sampling is based only on input-frame availability, not on test labels.
    blocks = choose_test_blocks(sorted(seq02_files), seed)
    rows: list[dict[str, Any]] = []
    for group, seq, indexes, lookup in [
        ("development", "01", dev, seq01_files),
        ("validation", "01", val, seq01_files),
    ]:
        for idx in indexes:
            rows.append({"group": group, "sequence": seq, "frame_index": idx,
                         "filename": lookup[idx].name, "seed": seed})
    for block_no, block in enumerate(blocks, start=1):
        for idx in block:
            rows.append({"group": "test", "test_block": block_no, "sequence": "02",
                         "frame_index": idx, "filename": seq02_files[idx].name, "seed": seed})
    frame_df = pd.DataFrame(rows).sort_values(["sequence", "group", "frame_index"]).reset_index(drop=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    frame_df.to_csv(output_dir / "selected_frames.csv", index=False)
    (output_dir / "selection_metadata.json").write_text(json.dumps({
        "student_last5": str(student_last5), "seed": seed,
        "development_count": len(dev), "validation_count": len(val),
        "test_blocks": blocks,
        "selection_rule": "Development/validation sets separated by at least five frame indices; test blocks contain five consecutive frames and are separated by at least five unused frames.",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return frame_df


def to_uint8(image: np.ndarray) -> np.ndarray:
    """Preserve native uint8 data; robustly scale only non-uint8 input types."""
    source = np.asarray(image)
    # Fluo-N2DH-GOWT1 images are already uint8. Do not stretch them before
    # baseline Otsu: the assignment baseline is grayscale -> Otsu -> components.
    if source.dtype == np.uint8:
        return source.copy()
    arr = np.asarray(source, dtype=np.float32)
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return np.zeros(arr.shape, dtype=np.uint8)
    lo, hi = np.percentile(finite, [0.5, 99.5])
    if hi <= lo:
        lo, hi = float(finite.min()), float(finite.max())
    if hi <= lo:
        return np.zeros(arr.shape, dtype=np.uint8)
    scaled = np.clip((arr - lo) * (255.0 / (hi - lo)), 0, 255)
    return scaled.astype(np.uint8)


def intensity_transform(image: np.ndarray, method: str) -> np.ndarray:
    if method == "none":
        return image.copy()
    if method == "contrast":
        lo, hi = np.percentile(image, [1, 99])
        if hi <= lo:
            return image.copy()
        return np.clip((image.astype(np.float32) - lo) * 255.0 / (hi - lo), 0, 255).astype(np.uint8)
    if method == "equalize":
        return cv2.equalizeHist(image)
    if method == "clahe":
        return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(image)
    raise ValueError(f"Bilinmeyen yoğunluk dönüşümü: {method}")


def spatial_filter(image: np.ndarray, method: str) -> np.ndarray:
    if method == "none":
        return image.copy()
    if method == "gaussian3":
        return cv2.GaussianBlur(image, (3, 3), 0)
    if method == "gaussian5":
        return cv2.GaussianBlur(image, (5, 5), 0)
    if method == "median3":
        return cv2.medianBlur(image, 3)
    if method == "sharpen":
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
        return cv2.filter2D(image, -1, kernel)
    raise ValueError(f"Bilinmeyen filtre: {method}")


def make_binary(image: np.ndarray, config: dict[str, Any]) -> np.ndarray:
    method = config["segmentation"]
    if method == "otsu":
        _, mask = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    elif method == "fixed":
        _, mask = cv2.threshold(image, int(config.get("fixed_threshold", 120)), 255, cv2.THRESH_BINARY)
    elif method == "adaptive":
        block = int(config.get("adaptive_block_size", 51))
        block = max(3, block if block % 2 == 1 else block + 1)
        block = min(block, min(image.shape) - (1 - min(image.shape) % 2))
        if block % 2 == 0:
            block -= 1
        if block < 3:
            raise ValueError("Adaptif eşikleme için görüntü boyutu çok küçük.")
        mask = cv2.adaptiveThreshold(image, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                     cv2.THRESH_BINARY, block, float(config.get("adaptive_C", 3)))
    else:
        raise ValueError(f"Bilinmeyen segmentasyon yöntemi: {method}")
    return mask


def morphology_sequence(mask: np.ndarray, operations: list[dict[str, Any]]) -> np.ndarray:
    result = mask.copy()
    for item in operations:
        op, size = item["op"], int(item["size"])
        if size < 1:
            raise ValueError("Morfolojik kernel boyutu pozitif olmalıdır.")
        if size % 2 == 0:
            size += 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        if op == "erosion":
            result = cv2.erode(result, kernel, iterations=1)
        elif op == "dilation":
            result = cv2.dilate(result, kernel, iterations=1)
        elif op == "opening":
            result = cv2.morphologyEx(result, cv2.MORPH_OPEN, kernel)
        elif op == "closing":
            result = cv2.morphologyEx(result, cv2.MORPH_CLOSE, kernel)
        else:
            raise ValueError(f"Bilinmeyen morfolojik işlem: {op}")
    return result


def labels_from_mask(mask: np.ndarray, config: dict[str, Any]) -> np.ndarray:
    binary = mask > 0
    if config.get("watershed", False) and np.any(binary):
        distance = ndi.distance_transform_edt(binary)
        coords = peak_local_max(
            distance,
            min_distance=int(config.get("peak_min_distance", 8)),
            threshold_abs=float(config.get("peak_threshold_abs", 3.0)),
            labels=binary.astype(np.uint8),
            exclude_border=False,
        )
        markers = np.zeros(binary.shape, dtype=np.int32)
        for label_id, coord in enumerate(coords, start=1):
            markers[tuple(coord)] = label_id
        if markers.max() == 0:
            marker_labels, _ = ndi.label(binary)
        else:
            marker_labels, _ = ndi.label(markers > 0)
        labels = watershed(-distance, marker_labels, mask=binary).astype(np.int32)
    else:
        labels, _ = ndi.label(binary)
    return labels


def count_labels(labels: np.ndarray, min_area: int, max_area: int = 0) -> int:
    if labels.size == 0 or labels.max() == 0:
        return 0
    counts = np.bincount(labels.ravel())
    areas = counts[1:]
    valid = areas >= int(min_area)
    if int(max_area) > 0:
        valid &= areas <= int(max_area)
    return int(np.count_nonzero(valid))


def process_image(raw: np.ndarray, config: dict[str, Any], return_stages: bool = False):
    base = to_uint8(raw)
    intensity = intensity_transform(base, config.get("intensity", "none"))
    filtered = spatial_filter(intensity, config.get("filter", "none"))
    raw_mask = make_binary(filtered, config)
    clean_mask = morphology_sequence(raw_mask, config.get("morphology", []))
    labels = labels_from_mask(clean_mask, config)
    count = count_labels(labels, int(config.get("min_area", 20)), int(config.get("max_area", 0)))
    if return_stages:
        return count, {"original_u8": base, "intensity": intensity, "filtered": filtered,
                       "raw_mask": raw_mask, "clean_mask": clean_mask, "labels": labels}
    return count


def evaluate_configs(frame_records: list[dict[str, Any]], configs: list[dict[str, Any]],
                     image_lookup: dict[int, Path], tra_dir: Path,
                     group_name: str) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for config in configs:
        errors, signed, times = [], [], []
        for record in frame_records:
            idx = int(record["frame_index"])
            raw = read_gray(image_lookup[idx])
            truth = reference_count(tra_dir, idx)
            start = time.perf_counter()
            prediction = process_image(raw, config)
            elapsed = time.perf_counter() - start
            errors.append(abs(prediction - truth))
            signed.append(prediction - truth)
            times.append(elapsed)
        row = {"group": group_name, "config_id": config.get("id", config.get("name", "config")),
               "config_name": config.get("name", ""), "MAE": float(np.mean(errors)),
               "RMSE": float(np.sqrt(np.mean(np.square(np.array(errors, dtype=float))))),
               "Bias": float(np.mean(signed)), "Exact_count_accuracy": float(np.mean(np.array(errors) == 0)),
               "mean_time_seconds": float(np.mean(times))}
        rows.append(row)
    return pd.DataFrame(rows)


def collect_records(selection: pd.DataFrame, group: str) -> list[dict[str, Any]]:
    return selection[selection["group"] == group].to_dict("records")


def write_dataset_overview(paths: DatasetPaths, selection: pd.DataFrame, out_dir: Path = RESULTS_DIR) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    overview: dict[str, Any] = {"dataset": DATASET_NAME, "sequences": {}}
    for name, seq_dir, tra_dir in [("01", paths.seq01, paths.gt01_tra), ("02", paths.seq02, paths.gt02_tra)]:
        files = image_files(seq_dir)
        if not files:
            continue
        sample = read_gray(files[0])
        # Do not inspect Sequence 02 annotation files before the locked-test stage.
        # Development metadata only records Sequence 01 annotation availability.
        annotated_count = (sum(gt_file(tra_dir, frame_number(p)).exists() for p in files)
                           if name == "01" else None)
        stats = {
            "frame_count": len(files), "annotated_frame_count": annotated_count,
            "first_image": files[0].name, "last_image": files[-1].name,
            "shape": list(sample.shape), "dtype": str(sample.dtype),
            "min": int(np.min(sample)), "max": int(np.max(sample)),
            "mean": float(np.mean(sample)), "std": float(np.std(sample)),
            "p01": float(np.percentile(sample, 1)), "p50": float(np.percentile(sample, 50)),
            "p99": float(np.percentile(sample, 99)),
        }
        overview["sequences"][name] = stats
    (out_dir / "dataset_overview.json").write_text(json.dumps(overview, ensure_ascii=False, indent=2), encoding="utf-8")
    return overview


def plot_intensity_comparison(image_path: Path, out_path: Path) -> None:
    raw = read_gray(image_path)
    base = to_uint8(raw)
    transforms = [("Orijinal (ölçeklenmiş)", base),
                  ("Contrast stretching", intensity_transform(base, "contrast")),
                  ("Histogram equalization", intensity_transform(base, "equalize")),
                  ("CLAHE", intensity_transform(base, "clahe"))]
    fig, axes = plt.subplots(2, 4, figsize=(14, 7))
    for j, (label, img) in enumerate(transforms):
        axes[0, j].imshow(img, cmap="gray", vmin=0, vmax=255)
        axes[0, j].set_title(label, fontsize=9)
        axes[0, j].axis("off")
        axes[1, j].hist(img.ravel(), bins=64, range=(0, 255), color="#526b8a")
        axes[1, j].set_xlim(0, 255)
        axes[1, j].set_title("Piksel histogramı", fontsize=8)
    fig.suptitle(f"Yoğunluk dönüşümleri: {image_path.name}", fontsize=12)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def plot_pipeline_stages(image_path: Path, config: dict[str, Any], out_path: Path) -> None:
    raw = read_gray(image_path)
    count, stages = process_image(raw, config, return_stages=True)
    fig, axes = plt.subplots(2, 3, figsize=(12, 8))
    items = [("Orijinal", stages["original_u8"]), ("Yoğunluk dönüşümü", stages["intensity"]),
             ("Filtrelenmiş", stages["filtered"]), ("İlk maske", stages["raw_mask"]),
             ("Morfoloji sonrası", stages["clean_mask"]), ("Bileşen etiketleri", stages["labels"])]
    for ax, (title, arr) in zip(axes.ravel(), items):
        if title == "Bileşen etiketleri":
            ax.imshow(arr, cmap="nipy_spectral")
        else:
            ax.imshow(arr, cmap="gray")
        ax.set_title(title, fontsize=9)
        ax.axis("off")
    fig.suptitle(f"Pipeline ara çıktıları | {image_path.name} | tahmin={count}", fontsize=12)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def plot_segmentation_comparison(image_path: Path, configs: list[dict[str, Any]], out_path: Path) -> None:
    raw = read_gray(image_path)
    fig, axes = plt.subplots(1, len(configs) + 1, figsize=(4 * (len(configs) + 1), 4))
    axes[0].imshow(to_uint8(raw), cmap="gray")
    axes[0].set_title("Orijinal", fontsize=9)
    axes[0].axis("off")
    for ax, config in zip(axes[1:], configs):
        count, stages = process_image(raw, config, return_stages=True)
        ax.imshow(stages["clean_mask"], cmap="gray")
        ax.set_title(f"{config['name']}\nSayı={count}", fontsize=8)
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def run_development_experiments(paths: DatasetPaths, selection: pd.DataFrame,
                                out_dir: Path = RESULTS_DIR) -> pd.DataFrame:
    lookup = {frame_number(p): p for p in image_files(paths.seq01)}
    records = collect_records(selection, "development")
    configs = []
    for exp in EXPERIMENTS:
        config = dict(BASELINE_CONFIG)
        config.update(exp)
        config["min_area"] = 20
        config["max_area"] = 0
        config["peak_min_distance"] = 8
        config["peak_threshold_abs"] = 3.0
        configs.append(config)
    results = evaluate_configs(records, configs, lookup, paths.gt01_tra, "development")
    results = results.merge(pd.DataFrame([{"config_id": e["id"], "name": e["name"],
                                            "intensity": e["intensity"], "filter": e["filter"],
                                            "segmentation": e["segmentation"],
                                            "morphology": json.dumps(e["morphology"], ensure_ascii=False),
                                            "watershed": e["watershed"]} for e in EXPERIMENTS]),
                            on="config_id", how="left")
    out_dir.mkdir(parents=True, exist_ok=True)
    results.to_csv(out_dir / "experiments.csv", index=False)
    return results.sort_values(["MAE", "RMSE", "mean_time_seconds"]).reset_index(drop=True)


def run_validation(paths: DatasetPaths, selection: pd.DataFrame,
                   out_dir: Path = RESULTS_DIR) -> tuple[pd.DataFrame, dict[str, Any]]:
    lookup = {frame_number(p): p for p in image_files(paths.seq01)}
    records = collect_records(selection, "validation")
    candidates = []
    for key, config in PIPELINES.items():
        cfg = dict(config)
        cfg["name"] = key
        candidates.append(cfg)
    metrics = evaluate_configs(records, candidates, lookup, paths.gt01_tra, "validation")
    metrics["pipeline"] = metrics["config_name"]
    complexity = {}
    for name, cfg in PIPELINES.items():
        # Lower score denotes a shorter, simpler processing chain.
        complexity[name] = (len(cfg.get("morphology", []))
                            + int(bool(cfg.get("watershed", False)))
                            + int(cfg.get("filter", "none") != "none"))
    metrics["complexity_score"] = metrics["pipeline"].map(complexity)
    metrics = metrics[["pipeline", "MAE", "RMSE", "Bias", "Exact_count_accuracy", "mean_time_seconds", "complexity_score"]]
    metrics = metrics.sort_values(["MAE", "RMSE", "mean_time_seconds", "complexity_score"]).reset_index(drop=True)
    selected_name = str(metrics.iloc[0]["pipeline"])
    chosen = dict(PIPELINES[selected_name])
    chosen["name"] = selected_name
    chosen["selection_rule"] = "Minimum validation MAE; ties resolved by RMSE, mean processing time and pipeline simplicity."
    chosen["validation_metrics"] = {k: float(metrics.iloc[0][k]) for k in ["MAE", "RMSE", "Bias", "Exact_count_accuracy", "mean_time_seconds"]}
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(out_dir / "validation_results.csv", index=False)
    (out_dir / "final_pipeline.json").write_text(json.dumps(chosen, ensure_ascii=False, indent=2), encoding="utf-8")
    return metrics, chosen


def run_locked_test_predictions(paths: DatasetPaths, selection: pd.DataFrame,
                                out_dir: Path = RESULTS_DIR) -> pd.DataFrame:
    """Predict test images and lock predictions before reading any test annotations."""
    test_records = collect_records(selection, "test")
    lookup = {frame_number(p): p for p in image_files(paths.seq02)}
    config_path = out_dir / "final_pipeline.json"
    if not config_path.exists():
        raise FileNotFoundError("Önce doğrulama çalıştırılmalı; final_pipeline.json bulunamadı.")
    final_config = json.loads(config_path.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for rec in sorted(test_records, key=lambda x: (int(x.get("test_block", 0)), int(x["frame_index"]))):
        idx = int(rec["frame_index"])
        raw = read_gray(lookup[idx])
        start = time.perf_counter()
        baseline_prediction = process_image(raw, BASELINE_CONFIG)
        baseline_time = time.perf_counter() - start
        start = time.perf_counter()
        final_prediction = process_image(raw, final_config)
        final_time = time.perf_counter() - start
        rows.append({"sequence": "02", "test_block": int(rec.get("test_block", 0)),
                     "frame_index": idx, "filename": lookup[idx].name,
                     "baseline_prediction": baseline_prediction,
                     "final_prediction": final_prediction,
                     "baseline_time_seconds": baseline_time,
                     "final_time_seconds": final_time})
    predictions = pd.DataFrame(rows).sort_values(["test_block", "frame_index"]).reset_index(drop=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    locked_path = out_dir / "test_predictions_locked.csv"
    predictions.to_csv(locked_path, index=False)
    # Store integrity hashes to document that the prediction file existed before evaluation.
    config_sha = hashlib.sha256(config_path.read_bytes()).hexdigest()
    pred_sha = hashlib.sha256(locked_path.read_bytes()).hexdigest()
    lock_info = {"locked_at_utc": datetime.now(timezone.utc).isoformat(),
                 "final_pipeline_sha256": config_sha,
                 "test_predictions_sha256": pred_sha,
                 "test_reference_annotations_read": False,
                 "note": "Bu kayıt, test referans sayıları okunmadan üretilmiştir."}
    (out_dir / "test_lock_manifest.json").write_text(json.dumps(lock_info, ensure_ascii=False, indent=2), encoding="utf-8")
    return predictions


def calculate_metrics(truth: np.ndarray, prediction: np.ndarray, times: np.ndarray) -> dict[str, float]:
    error = prediction.astype(float) - truth.astype(float)
    return {"MAE": float(np.mean(np.abs(error))),
            "RMSE": float(np.sqrt(np.mean(error ** 2))),
            "Bias": float(np.mean(error)),
            "Exact_count_accuracy": float(np.mean(error == 0)),
            "mean_time_seconds": float(np.mean(times))}



def verify_test_lock_pushed_to_github(out_dir: Path = RESULTS_DIR) -> dict[str, str]:
    """Verify that locked predictions/config are committed and pushed before test labels are opened."""
    project_dir = Path(out_dir).resolve().parent
    required_files = [
        "README.md", "requirements.txt", "cell_counting.py", "finalize_report.py",
        "results/selected_frames.csv", "results/selection_metadata.json", "results/dataset_overview.json",
        "results/experiments.csv", "results/candidate_development_results.csv",
        "results/validation_results.csv", "results/final_pipeline.json",
        "results/test_predictions_locked.csv", "results/test_lock_manifest.json",
    ]

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(project_dir), *args],
            capture_output=True, text=True, check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"Git doğrulaması başarısız ({' '.join(args)}): {detail}")
        return result.stdout.strip()

    top = Path(git("rev-parse", "--show-toplevel")).resolve()
    if top != project_dir:
        raise RuntimeError(f"Git repository kökü proje klasörü değil: {top}")
    branch = git("branch", "--show-current")
    if not branch:
        raise RuntimeError("Git branch adı okunamadı. Önce 'git branch -M main' komutunu çalıştırın.")

    # The notebook is required in the lock commit, but it is deliberately not
    # hash-compared: the user must toggle the confirmation cell after pushing
    # the lock commit, and Jupyter/Colab may autosave that one-line edit.
    notebook_path = project_dir / "main.ipynb"
    if not notebook_path.is_file():
        raise FileNotFoundError("main.ipynb dosyası bulunamadı.")
    notebook_commit = subprocess.run(
        ["git", "-C", str(project_dir), "cat-file", "-e", "HEAD:main.ipynb"],
        capture_output=True, check=False,
    )
    if notebook_commit.returncode != 0:
        raise RuntimeError("main.ipynb kilitleme commit'inde bulunmuyor; önce git add/commit yapın.")

    for relative in required_files:
        path = project_dir / relative
        if not path.is_file():
            raise FileNotFoundError(f"Kilitleme commit'i için gerekli dosya eksik: {relative}")
        committed_result = subprocess.run(
            ["git", "-C", str(project_dir), "show", f"HEAD:{relative}"],
            capture_output=True, check=False,
        )
        if committed_result.returncode != 0:
            raise RuntimeError(f"{relative} dosyası HEAD commit'inde bulunmuyor; önce git add/commit yapın.")
        if hashlib.sha256(committed_result.stdout).hexdigest() != hashlib.sha256(path.read_bytes()).hexdigest():
            raise RuntimeError(
                f"{relative} dosyası mevcut Git commit'indeki içerikle aynı değil. "
                "Önce dosyaları commit edip GitHub'a gönderin."
            )

    remote_url = git("remote", "get-url", "origin")
    remote_rows = git("ls-remote", "origin", f"refs/heads/{branch}").splitlines()
    remote_hash = remote_rows[0].split()[0] if remote_rows else ""
    head_hash = git("rev-parse", "HEAD")
    if not remote_hash:
        raise RuntimeError(f"GitHub üzerinde '{branch}' dalı bulunamadı. Önce git push yapın.")
    if remote_hash != head_hash:
        raise RuntimeError("Yerel kilitleme commit'i GitHub'daki dal ile eşleşmiyor. Önce git push yapın.")

    return {"repository": remote_url, "branch": branch, "commit": head_hash}

def evaluate_locked_test(paths: DatasetPaths, out_dir: Path = RESULTS_DIR,
                         require_github_commit: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Evaluate only after locked files have been committed and pushed to GitHub."""
    if require_github_commit:
        commit = verify_test_lock_pushed_to_github(out_dir)
        print(f"Test kilidi doğrulandı: {commit['branch']} @ {commit['commit'][:12]} ({commit['repository']})")
    locked_path = out_dir / "test_predictions_locked.csv"
    manifest_path = out_dir / "test_lock_manifest.json"
    if not locked_path.exists() or not manifest_path.exists():
        raise FileNotFoundError("Test tahminleri kilitlenmeden test referansları okunamaz.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("test_reference_annotations_read") is not False:
        raise RuntimeError("Kilit manifesti beklenen test güvenliği durumunda değil.")
    config_path = out_dir / "final_pipeline.json"
    locked_prediction_hash = hashlib.sha256(locked_path.read_bytes()).hexdigest()
    locked_config_hash = hashlib.sha256(config_path.read_bytes()).hexdigest()
    if locked_prediction_hash != manifest.get("test_predictions_sha256"):
        raise RuntimeError("Kilitli test tahmin dosyasının özeti değişmiş; test anotasyonları açılmadı.")
    if locked_config_hash != manifest.get("final_pipeline_sha256"):
        raise RuntimeError("Nihai pipeline ayarı kilitlemeden sonra değişmiş; test anotasyonları açılmadı.")
    predictions = pd.read_csv(locked_path)
    # This is the first function in the project that opens Sequence 02 reference masks.
    truths = [reference_count(paths.gt02_tra, int(idx)) for idx in predictions["frame_index"]]
    predictions["reference_count"] = truths
    predictions["baseline_absolute_error"] = np.abs(predictions["baseline_prediction"] - predictions["reference_count"])
    predictions["final_absolute_error"] = np.abs(predictions["final_prediction"] - predictions["reference_count"])
    predictions.to_csv(out_dir / "test_results.csv", index=False)
    summary_rows = []
    summary_rows.append({"method": "Baseline", **calculate_metrics(
        predictions["reference_count"].to_numpy(), predictions["baseline_prediction"].to_numpy(),
        predictions["baseline_time_seconds"].to_numpy())})
    summary_rows.append({"method": "Nihai pipeline", **calculate_metrics(
        predictions["reference_count"].to_numpy(), predictions["final_prediction"].to_numpy(),
        predictions["final_time_seconds"].to_numpy())})
    summary = pd.DataFrame(summary_rows)
    summary.to_csv(out_dir / "test_summary_metrics.csv", index=False)
    return predictions, summary


def plot_temporal_blocks(test_results: pd.DataFrame, out_dir: Path = RESULTS_DIR) -> list[Path]:
    """Save each test block separately and as a compact three-panel report figure."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    groups = [(int(block_no), group.sort_values("frame_index"))
              for block_no, group in test_results.groupby("test_block")]
    if len(groups) != 3:
        raise ValueError(f"Zamansal analiz için üç test bloğu bekleniyordu; bulunan: {len(groups)}")

    for block_no, group in groups:
        fig, ax = plt.subplots(figsize=(8, 4.5))
        ax.plot(group["frame_index"], group["reference_count"], marker="o", label="Gerçek sayı")
        ax.plot(group["frame_index"], group["baseline_prediction"], marker="s", label="Baseline")
        ax.plot(group["frame_index"], group["final_prediction"], marker="^", label="Nihai pipeline")
        ax.set_xlabel("Kare numarası")
        ax.set_ylabel("Hücre sayısı")
        ax.set_title(f"Test bloğu {block_no}: zamansal hücre sayısı")
        ax.grid(alpha=0.25)
        ax.legend()
        fig.tight_layout()
        path = out_dir / f"temporal_block_{block_no}.png"
        fig.savefig(path, dpi=180, bbox_inches="tight")
        plt.close(fig)
        paths.append(path)

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.2), sharey=True)
    for ax, (block_no, group) in zip(axes, groups):
        ax.plot(group["frame_index"], group["reference_count"], marker="o", label="Gerçek sayı")
        ax.plot(group["frame_index"], group["baseline_prediction"], marker="s", label="Baseline")
        ax.plot(group["frame_index"], group["final_prediction"], marker="^", label="Nihai pipeline")
        ax.set_title(f"Test bloğu {block_no}")
        ax.set_xlabel("Kare")
        ax.grid(alpha=0.25)
        ax.tick_params(axis="both", labelsize=7)
    axes[0].set_ylabel("Hücre sayısı")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False, fontsize=8)
    fig.suptitle("Üç test bloğunda zamansal hücre sayısı", fontsize=11)
    fig.tight_layout(rect=(0, 0.12, 1, 0.92))
    overview_path = out_dir / "temporal_blocks_overview.png"
    fig.savefig(overview_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    paths.append(overview_path)
    return paths


def save_representative_test_images(paths: DatasetPaths, test_results: pd.DataFrame,
                                    final_config: dict[str, Any], out_dir: Path = RESULTS_DIR) -> None:
    lookup = {frame_number(p): p for p in image_files(paths.seq02)}
    out_dir.mkdir(parents=True, exist_ok=True)
    # Include the best and worst final-pipeline count errors for qualitative inspection.
    ranked = test_results.sort_values("final_absolute_error")
    chosen = []
    if not ranked.empty:
        chosen.append(("successful", ranked.iloc[0]))
        if len(ranked) > 1:
            chosen.append(("challenging", ranked.iloc[-1]))
    for label, row in chosen:
        image_path = lookup[int(row["frame_index"])]
        plot_pipeline_stages(image_path, final_config, out_dir / f"test_{label}_pipeline_stages.png")


def run_full_workflow(student_last5: str, data_dir: Path = DEFAULT_DATA_DIR,
                      out_dir: Path = RESULTS_DIR) -> dict[str, Any]:
    """Convenience runner. Recommended notebook uses the stages separately."""
    paths = ensure_dataset(data_dir)
    selection = build_selection(paths, student_last5, out_dir)
    overview = write_dataset_overview(paths, selection, out_dir)
    experiments = run_development_experiments(paths, selection, out_dir)
    validation, final_config = run_validation(paths, selection, out_dir)
    locked = run_locked_test_predictions(paths, selection, out_dir)
    return {"paths": paths, "selection": selection, "overview": overview,
            "experiments": experiments, "validation": validation,
            "final_config": final_config, "locked_predictions": locked,
            "test_evaluation_pending_github_commit": True}
