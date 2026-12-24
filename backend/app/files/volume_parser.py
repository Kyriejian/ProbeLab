"""Medical volume (NIfTI / DICOM) parser, NumPy array inspector, and Phase 2 scientific sample generator."""
from __future__ import annotations

import base64
import math
import struct
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np
import pydicom


def _downsample_if_needed(arr: np.ndarray, max_dim: int = 192) -> tuple[np.ndarray, list[int]]:
    factors = [max(1, math.ceil(s / max_dim)) for s in arr.shape]
    if any(f > 1 for f in factors):
        arr = arr[:: factors[0], :: factors[1], :: factors[2]]
    return arr, factors


def parse_medical_volume(path: Path) -> dict[str, Any]:
    """Load NIfTI (.nii/.nii.gz) or DICOM (.dcm/.dicom or sibling DICOM stack) into a 3D MPR payload."""
    if not path.is_file():
        raise FileNotFoundError(f"Volume file not found: {path}")

    lower = path.name.lower()
    metadata: dict[str, Any] = {"filename": path.name}

    if lower.endswith((".nii", ".nii.gz")):
        img = nib.load(str(path))
        img = nib.as_closest_canonical(img)
        raw = np.asarray(img.get_fdata(dtype=np.float32))
        if raw.ndim == 4:
            raw = raw[:, :, :, 0]
        elif raw.ndim == 2:
            raw = raw[:, :, np.newaxis]
        elif raw.ndim != 3:
            raise ValueError(f"Unsupported NIfTI dimensionality: {raw.shape}")
        zooms = [float(z) for z in img.header.get_zooms()[:3]]
        while len(zooms) < 3:
            zooms.append(1.0)
        metadata.update(
            {
                "format": "NIfTI",
                "modality": str(img.header.get("descrip", b"").tobytes().decode("utf-8", errors="ignore").strip("\x00 ") or "Volume"),
                "voxel_spacing": zooms,
                "original_shape": list(raw.shape),
                "units": "Intensity / HU",
            }
        )
        vol = raw
    elif lower.endswith((".dcm", ".dicom")):
        ds = pydicom.dcmread(str(path), force=True)
        # Check if sibling .dcm files form a 3D series in the same directory
        siblings = sorted(
            p for p in path.parent.iterdir() if p.is_file() and p.suffix.lower() in {".dcm", ".dicom"}
        )
        series_uid = getattr(ds, "SeriesInstanceUID", None)
        slices: list[tuple[float, np.ndarray]] = []
        if len(siblings) > 1 and series_uid:
            for sib in siblings[:256]:
                try:
                    sds = pydicom.dcmread(str(sib), force=True)
                    if getattr(sds, "SeriesInstanceUID", None) != series_uid:
                        continue
                    px = sds.pixel_array.astype(np.float32)
                    slope = float(getattr(sds, "RescaleSlope", 1.0))
                    intercept = float(getattr(sds, "RescaleIntercept", 0.0))
                    px = px * slope + intercept
                    ipp = getattr(sds, "ImagePositionPatient", None)
                    zpos = float(ipp[2]) if ipp and len(ipp) >= 3 else float(getattr(sds, "InstanceNumber", len(slices)))
                    if px.ndim == 2:
                        slices.append((zpos, px))
                except Exception:
                    continue
        if len(slices) >= 2:
            slices.sort(key=lambda pair: pair[0])
            vol = np.stack([s[1] for s in slices], axis=-1)  # (H, W, Z)
        else:
            px = ds.pixel_array.astype(np.float32)
            slope = float(getattr(ds, "RescaleSlope", 1.0))
            intercept = float(getattr(ds, "RescaleIntercept", 0.0))
            px = px * slope + intercept
            if px.ndim == 2:
                vol = px[:, :, np.newaxis]
            elif px.ndim == 3:
                # Multi-frame DICOM is usually (frames, rows, cols) -> transpose to (rows, cols, frames)
                vol = np.transpose(px, (1, 2, 0))
            else:
                raise ValueError(f"Unsupported DICOM array shape: {px.shape}")

        ps = getattr(ds, "PixelSpacing", [1.0, 1.0])
        st = float(getattr(ds, "SliceThickness", 1.0) or 1.0)
        spacing = [float(ps[0]), float(ps[1]), st] if len(ps) >= 2 else [1.0, 1.0, st]
        metadata.update(
            {
                "format": "DICOM",
                "modality": str(getattr(ds, "Modality", "DICOM")),
                "study_description": str(getattr(ds, "StudyDescription", "") or getattr(ds, "SeriesDescription", "")),
                "voxel_spacing": spacing,
                "original_shape": list(vol.shape),
                "units": "HU" if str(getattr(ds, "Modality", "")).upper() == "CT" else "Intensity",
            }
        )
    else:
        raise ValueError("Unsupported volume format; expected .nii, .nii.gz, .dcm, or .dicom")

    vol = np.nan_to_num(vol, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    vol, downsample = _downsample_if_needed(vol, max_dim=192)
    vmin = float(np.min(vol))
    vmax = float(np.max(vol))
    p1 = float(np.percentile(vol, 1))
    p99 = float(np.percentile(vol, 99))
    span = vmax - vmin if vmax > vmin else 1.0

    # Quantize to uint16 for lossless-feeling fast transfer + exact inverse intensity mapping
    quant = np.clip(np.round(((vol - vmin) / span) * 65535.0), 0, 65535).astype("<u2")
    raw_b64 = base64.b64encode(quant.tobytes(order="C")).decode("ascii")

    default_window = max(1.0, p99 - p1)
    default_level = (p99 + p1) / 2.0

    return {
        "metadata": {
            **metadata,
            "shape": [int(s) for s in vol.shape],  # [X, Y, Z]
            "downsample": downsample,
            "min": vmin,
            "max": vmax,
            "p1": p1,
            "p99": p99,
            "default_window": default_window,
            "default_level": default_level,
        },
        "encoding": "uint16-le-base64",
        "data_b64": raw_b64,
    }


def inspect_numpy_array(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Array file not found: {path}")
    if path.suffix.lower() == ".npz":
        with np.load(str(path), allow_pickle=False) as archive:
            keys = list(archive.files)[:20]
            arrays = {}
            for k in keys:
                a = archive[k]
                arrays[k] = _summarize_ndarray(a)
            return {"format": "NPZ", "keys": keys, "arrays": arrays}
    arr = np.load(str(path), allow_pickle=False)
    return {"format": "NPY", "summary": _summarize_ndarray(arr)}


def _summarize_ndarray(arr: np.ndarray) -> dict[str, Any]:
    info: dict[str, Any] = {"shape": list(arr.shape), "dtype": str(arr.dtype), "size": int(arr.size)}
    if np.issubdtype(arr.dtype, np.number) and arr.size > 0:
        clean = arr[np.isfinite(arr)] if np.issubdtype(arr.dtype, np.floating) else arr
        if clean.size > 0:
            info.update(
                {
                    "min": float(np.min(clean)),
                    "max": float(np.max(clean)),
                    "mean": float(np.mean(clean)),
                    "std": float(np.std(clean)),
                }
            )
    return info


def seed_scientific_samples(workspace_root: Path) -> list[dict[str, str]]:
    """Generate 3 real scientific sample artifacts (PDB molecule, NIfTI brain phantom, STL 3D mesh)."""
    samples_dir = workspace_root / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)
    created: list[dict[str, str]] = []

    # 1. Real 24-residue alpha-helix protein PDB (ideal geometry: 3.6 res/turn, rise 1.5 A, radius 2.3 A)
    pdb_path = samples_dir / "alpha_helix.pdb"
    residues = [
        "MET", "ALA", "GLU", "LEU", "LYS", "ALA", "VAL", "PHE",
        "ARG", "ASP", "LEU", "ALA", "GLN", "LYS", "ILE", "TYR",
        "GLU", "ALA", "LEU", "ARG", "VAL", "ASP", "TRP", "GLY",
    ]
    pdb_lines = [
        "HEADER    DE NOVO ALPHA HELIX                     20-DEC-26   DLP1",
        "TITLE     DEEPLAB 24-RESIDUE AMPHIPATHIC ALPHA-HELIX BENCHMARK",
        "HELIX    1   1 MET A    1  GLY A   24  1                                  24",
    ]
    atom_id = 1
    for i, res in enumerate(residues, 1):
        theta = math.radians((i - 1) * 100.0)
        z = (i - 1) * 1.5
        r_ca = 2.3
        # Backbone N, CA, C, O + CB
        coords = [
            ("N", r_ca * math.cos(theta - 0.32), r_ca * math.sin(theta - 0.32), z - 0.52, "N"),
            ("CA", r_ca * math.cos(theta), r_ca * math.sin(theta), z, "C"),
            ("C", r_ca * math.cos(theta + 0.32), r_ca * math.sin(theta + 0.32), z + 0.55, "C"),
            ("O", (r_ca + 0.65) * math.cos(theta + 0.38), (r_ca + 0.65) * math.sin(theta + 0.38), z + 1.15, "O"),
        ]
        if res != "GLY":
            coords.append(("CB", (r_ca + 1.45) * math.cos(theta), (r_ca + 1.45) * math.sin(theta), z + 0.12, "C"))
        for aname, x, y, az, elem in coords:
            pdb_lines.append(
                f"ATOM  {atom_id:5d}  {aname:<3s} {res:>3s} A{i:4d}    {x:8.3f}{y:8.3f}{az:8.3f}  1.00 {88.0 + (i % 10):5.2f}          {elem:>2s}"
            )
            atom_id += 1
    pdb_lines.append("TER")
    pdb_lines.append("END")
    pdb_path.write_text("\n".join(pdb_lines) + "\n", encoding="utf-8")
    created.append({"path": "samples/alpha_helix.pdb", "name": "alpha_helix.pdb", "preview_kind": "molecule"})

    # 2. Real 3D NIfTI-1 Brain Phantom (.nii.gz, 64x64x48, realistic CT/MR Hounsfield intensities)
    nii_path = samples_dir / "brain_phantom.nii.gz"
    nx, ny, nz = 64, 64, 48
    x = np.linspace(-1.0, 1.0, nx, dtype=np.float32)[:, None, None]
    y = np.linspace(-1.0, 1.0, ny, dtype=np.float32)[None, :, None]
    z = np.linspace(-1.0, 1.0, nz, dtype=np.float32)[None, None, :]
    vol = np.full((nx, ny, nz), -1000.0, dtype=np.float32)  # Air (-1000 HU)
    skull_outer = (x / 0.78) ** 2 + (y / 0.88) ** 2 + (z / 0.76) ** 2 <= 1.0
    skull_inner = (x / 0.70) ** 2 + (y / 0.80) ** 2 + (z / 0.68) ** 2 <= 1.0
    vol[skull_outer] = 750.0  # Cortical bone (+750 HU)
    vol[skull_inner] = 36.0   # Gray matter (+36 HU)
    white_matter = (x / 0.56) ** 2 + (y / 0.64) ** 2 + (z / 0.52) ** 2 <= 1.0
    vol[white_matter] = 28.0  # White matter (+28 HU)
    # Lateral ventricles (CSF ~ 4 HU)
    vent_l = ((x + 0.14) / 0.09) ** 2 + ((y - 0.02) / 0.24) ** 2 + ((z - 0.04) / 0.12) ** 2 <= 1.0
    vent_r = ((x - 0.14) / 0.09) ** 2 + ((y - 0.02) / 0.24) ** 2 + ((z - 0.04) / 0.12) ** 2 <= 1.0
    vol[vent_l | vent_r] = 4.0
    # Hyperdense research ROI nodule (+140 HU)
    roi = ((x - 0.26) / 0.11) ** 2 + ((y + 0.18) / 0.11) ** 2 + ((z - 0.08) / 0.11) ** 2 <= 1.0
    vol[roi] = 145.0
    # Subtle anatomical gradient for realism
    rng = np.random.default_rng(42)
    vol[skull_inner] += rng.normal(0.0, 2.2, size=int(np.sum(skull_inner))).astype(np.float32)
    affine = np.diag([1.5, 1.5, 2.0, 1.0])
    nii = nib.Nifti1Image(vol, affine)
    nii.header["descrip"] = b"CT Brain Phantom (HU)"
    nib.save(nii, str(nii_path))
    created.append({"path": "samples/brain_phantom.nii.gz", "name": "brain_phantom.nii.gz", "preview_kind": "volume"})

    # 3. Real Binary STL 3D Parametric Torus-Knot Surface Mesh (p=2, q=3)
    stl_path = samples_dir / "torus_knot.stl"
    nu, nv = 96, 20
    R, r_tube = 14.0, 3.2

    def knot_pt(u: float) -> np.ndarray:
        p, q = 2.0, 3.0
        cu, su = math.cos(p * u), math.sin(p * u)
        cq, sq = math.cos(q * u), math.sin(q * u)
        rad = R + 5.0 * cq
        return np.array([rad * cu, rad * su, 5.0 * sq], dtype=np.float64)

    ring_pts = np.zeros((nu, nv, 3), dtype=np.float32)
    for i in range(nu):
        u = 2.0 * math.pi * i / nu
        c = knot_pt(u)
        c_next = knot_pt(u + 1e-4)
        t_vec = c_next - c
        t_vec /= np.linalg.norm(t_vec) + 1e-9
        up = np.array([0.0, 0.0, 1.0]) if abs(t_vec[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        n_vec = np.cross(t_vec, up)
        n_vec /= np.linalg.norm(n_vec) + 1e-9
        b_vec = np.cross(t_vec, n_vec)
        for j in range(nv):
            v = 2.0 * math.pi * j / nv
            ring_pts[i, j] = (c + r_tube * (math.cos(v) * n_vec + math.sin(v) * b_vec)).astype(np.float32)

    tris: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    for i in range(nu):
        ni = (i + 1) % nu
        for j in range(nv):
            nj = (j + 1) % nv
            p00, p10 = ring_pts[i, j], ring_pts[ni, j]
            p11, p01 = ring_pts[ni, nj], ring_pts[i, nj]
            tris.append((p00, p10, p11))
            tris.append((p00, p11, p01))

    buf = bytearray(80 + 4 + len(tris) * 50)
    header_txt = b"DeepLab Scientific Parametric Torus Knot Mesh (Binary STL)"
    buf[: len(header_txt)] = header_txt
    struct.pack_into("<I", buf, 80, len(tris))
    offset = 84
    for a, b, c in tris:
        n = np.cross(b - a, c - a)
        norm = float(np.linalg.norm(n))
        if norm > 1e-9:
            n = n / norm
        struct.pack_into("<12fH", buf, offset, float(n[0]), float(n[1]), float(n[2]),
                         float(a[0]), float(a[1]), float(a[2]),
                         float(b[0]), float(b[1]), float(b[2]),
                         float(c[0]), float(c[1]), float(c[2]), 0)
        offset += 50
    stl_path.write_bytes(bytes(buf))
    created.append({"path": "samples/torus_knot.stl", "name": "torus_knot.stl", "preview_kind": "mesh"})

    return created
