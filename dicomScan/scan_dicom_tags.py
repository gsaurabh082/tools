#!/usr/bin/env python3
"""
Pure-stdlib DICOM tag scanner (no pydicom available in this sandbox / no network access
to install it). Walks a directory of .dcm files, groups by SeriesInstanceUID, and reports
whether the tags the acquisition-duration feature depends on are present:

  Common:
    (0008,0060) Modality
    (0008,0022)/(0008,0032) Acquisition Date/Time (split)
    (0008,002A) Acquisition DateTime (combined)
  CT:
    (0018,1150) Exposure Time (ms)
    (0043,104E) GE private "Duration of X-ray on" (s)
  NM/PET:
    (0018,1242) Actual Frame Duration (ms)
    (0009,106D) GEHC private "PET Acquisition Duration" (s) -- plus dumps whatever private
    creator strings live in the (0009,0010-00FF) block range so the private-tag assumption
    can be sanity-checked per file.

Only reads the header (stops at PixelData), so this is fast and safe on large series.
"""
import os
import sys
import struct
import json
from collections import defaultdict

EXPLICIT_LONG_VRS = {"OB", "OW", "OF", "SQ", "UT", "UN", "OD", "OL", "UC", "UR"}

TAGS_OF_INTEREST = {
    (0x0008, 0x0018): "SOPInstanceUID",
    (0x0008, 0x0060): "Modality",
    (0x0008, 0x0022): "AcquisitionDate",
    (0x0008, 0x0032): "AcquisitionTime",
    (0x0008, 0x002A): "AcquisitionDateTime",
    (0x0008, 0x0021): "SeriesDate",
    (0x0008, 0x0031): "SeriesTime",
    (0x0008, 0x0023): "ContentDate",
    (0x0008, 0x0033): "ContentTime",
    (0x0018, 0x1150): "ExposureTime",
    (0x0018, 0x1242): "ActualFrameDuration",
    (0x0043, 0x104E): "DurationOfXrayOn_GEprivate",
    (0x0020, 0x000D): "StudyInstanceUID",
    (0x0020, 0x000E): "SeriesInstanceUID",
    (0x0020, 0x0011): "SeriesNumber",
    (0x0008, 0x103E): "SeriesDescription",
    (0x0008, 0x0070): "Manufacturer",
    (0x0008, 0x1090): "ManufacturerModelName",
}

PRIVATE_TARGETS = {
    0x0009: {0x106D: "GEHC_PET_AcquisitionDuration"},
}


def read_file_meta_and_dataset_tags(path):
    with open(path, "rb") as f:
        data = f.read()

    if len(data) < 132 or data[128:132] != b"DICM":
        return None  # not a standard-preamble DICOM file

    pos = 132
    out = {}
    private_creators = defaultdict(dict)  # group -> {block_id: creator_str}

    def read_explicit(pos):
        group, elem = struct.unpack_from("<HH", data, pos)
        pos += 4
        vr = data[pos:pos + 2].decode("ascii", "replace")
        pos += 2
        if vr in EXPLICIT_LONG_VRS:
            pos += 2  # reserved
            (length,) = struct.unpack_from("<I", data, pos)
            pos += 4
        else:
            (length,) = struct.unpack_from("<H", data, pos)
            pos += 2
        return group, elem, vr, length, pos

    def read_implicit(pos):
        group, elem = struct.unpack_from("<HH", data, pos)
        pos += 4
        (length,) = struct.unpack_from("<I", data, pos)
        pos += 4
        return group, elem, None, length, pos

    # --- Parse file meta group (0002,xxxx), always Explicit VR LE ---
    transfer_syntax = "1.2.840.10008.1.2.1"  # default assumption if meta group missing
    meta_end = len(data)
    while pos < len(data):
        if pos + 8 > len(data):
            break
        group = struct.unpack_from("<H", data, pos)[0]
        if group != 0x0002:
            meta_end = pos
            break
        group, elem, vr, length, new_pos = read_explicit(pos)
        if length == 0xFFFFFFFF:
            break
        value = data[new_pos:new_pos + length]
        if (group, elem) == (0x0002, 0x0010):
            transfer_syntax = value.decode("ascii", "replace").strip(" \x00")
        pos = new_pos + length
        meta_end = pos

    implicit = transfer_syntax == "1.2.840.10008.1.2"
    explicit_be = transfer_syntax == "1.2.840.10008.1.2.2"
    pos = meta_end

    if explicit_be:
        return {"__error__": "explicit-big-endian-unsupported", "TransferSyntax": transfer_syntax}

    # --- Parse main dataset until PixelData (7FE0,0010) or EOF ---
    while pos < len(data) - 8:
        try:
            if implicit:
                group, elem, vr, length, new_pos = read_implicit(pos)
            else:
                group, elem, vr, length, new_pos = read_explicit(pos)
        except struct.error:
            break

        if (group, elem) == (0x7FE0, 0x0010):
            break  # pixel data - stop, we don't need it and it can be huge

        if length == 0xFFFFFFFF:
            # undefined-length sequence/item -- skip by scanning for its delimiter
            delimiter = struct.pack("<HH", 0xFFFE, 0xE0DD if vr == "SQ" or vr is None else 0xE00D)
            idx = data.find(delimiter, new_pos)
            if idx == -1:
                break
            pos = idx + 8
            continue

        value_bytes = data[new_pos:new_pos + length]
        pos = new_pos + length

        # Track private creator strings (group,0010-00FF) so we can resolve private blocks.
        if 0x0010 <= elem <= 0x00FF and group % 2 == 1:
            private_creators[group][elem] = value_bytes.decode("ascii", "replace").strip(" \x00")

        if (group, elem) in TAGS_OF_INTEREST:
            name = TAGS_OF_INTEREST[(group, elem)]
            out[name] = value_bytes.decode("ascii", "replace").strip(" \x00")

        if group in PRIVATE_TARGETS and elem in PRIVATE_TARGETS[group]:
            name = PRIVATE_TARGETS[group][elem]
            out[name] = value_bytes.decode("ascii", "replace").strip(" \x00")

    out["__private_creators__"] = {g: dict(v) for g, v in private_creators.items()}
    out["__transfer_syntax__"] = transfer_syntax
    return out


def main(root):
    series = defaultdict(list)
    errors = []
    total = 0
    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            if not fn.lower().endswith(".dcm"):
                continue
            total += 1
            path = os.path.join(dirpath, fn)
            try:
                tags = read_file_meta_and_dataset_tags(path)
            except Exception as e:
                errors.append((path, repr(e)))
                continue
            if tags is None:
                errors.append((path, "no DICM preamble"))
                continue
            if "__error__" in tags:
                errors.append((path, tags["__error__"]))
                continue
            suid = tags.get("SeriesInstanceUID", "UNKNOWN_SERIES_" + os.path.dirname(path))
            series[suid].append((path, tags))

    print(f"Total .dcm files scanned: {total}")
    print(f"Series found: {len(series)}")
    print(f"Parse errors: {len(errors)}")
    for p, e in errors[:10]:
        print(f"  ERROR {p}: {e}")
    print()

    summary = []
    for suid, items in series.items():
        first = items[0][1]
        modality = first.get("Modality", "?")
        n = len(items)

        n_with_acq_dt = sum(1 for _, t in items if t.get("AcquisitionDateTime"))
        n_with_acq_date_time_split = sum(
            1 for _, t in items if t.get("AcquisitionDate") and t.get("AcquisitionTime"))
        n_with_exposure_time = sum(1 for _, t in items if t.get("ExposureTime"))
        n_with_duration_xray = sum(1 for _, t in items if t.get("DurationOfXrayOn_GEprivate"))
        n_with_frame_duration = sum(1 for _, t in items if t.get("ActualFrameDuration"))
        n_with_gehc_pet_dur = sum(1 for _, t in items if t.get("GEHC_PET_AcquisitionDuration"))

        # collect distinct acquisition timestamps to see if a spread is even computable
        distinct_ts = set()
        for _, t in items:
            if t.get("AcquisitionDateTime"):
                distinct_ts.add(t["AcquisitionDateTime"][:14])
            elif t.get("AcquisitionDate") and t.get("AcquisitionTime"):
                distinct_ts.add((t["AcquisitionDate"] + t["AcquisitionTime"])[:14])

        creators_0009 = set()
        for _, t in items:
            pc = t.get("__private_creators__", {}).get(0x0009, {})
            creators_0009.update(pc.values())

        summary.append({
            "SeriesInstanceUID": suid,
            "Modality": modality,
            "SeriesDescription": first.get("SeriesDescription"),
            "Manufacturer": first.get("Manufacturer"),
            "ManufacturerModelName": first.get("ManufacturerModelName"),
            "NumInstances": n,
            "HasAcquisitionDateTime_combined": n_with_acq_dt,
            "HasAcquisitionDate+Time_split": n_with_acq_date_time_split,
            "DistinctAcquisitionTimestamps": len(distinct_ts),
            "HasExposureTime_CT": n_with_exposure_time,
            "HasDurationOfXrayOn_CTprivate": n_with_duration_xray,
            "HasActualFrameDuration_NM": n_with_frame_duration,
            "HasGehcPetAcquisitionDuration_NM": n_with_gehc_pet_dur,
            "PrivateCreators_group0009": sorted(creators_0009),
            "SampleFile": items[0][0],
        })

    summary.sort(key=lambda s: (s["Modality"], s["SeriesInstanceUID"]))
    for s in summary:
        print(json.dumps(s, indent=2))
        print()

    return summary


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    main(root)
