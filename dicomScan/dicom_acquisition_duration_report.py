#!/usr/bin/env python3
"""
DICOM acquisition-duration tag availability report (pure stdlib, no pydicom needed).

What this does differently from scan_dicom_tags.py:
  - Prints/reports DICOM *keyword names* (e.g. "AcquisitionDateTime", "ExposureTime")
    instead of raw (group,elem) tags, using a small built-in tag dictionary.
  - Explicitly reports which keyword actually supplies the per-instance acquisition
    timestamp in each series -- mirroring AcquisitionDurationCapture's own precedence
    (combined AcquisitionDateTime first, then split AcquisitionDate+AcquisitionTime,
    else "none usable") -- plus lists other date/time keywords found on the files as
    informational context (NOT used by the real resolver, just useful when investigating
    a vendor's naming quirks).
  - Auto-discovers every folder under the given root that directly contains .dcm files
    and treats each as its own dataset, so as you drop in more study folders this can
    be re-run against the parent folder and each study gets its own report.
  - Writes a SEPARATE report (both .json and .txt) INTO each dataset folder itself
    (next to its .dcm files), so old reports are never mixed with newly added folders.

Usage:
  python3 dicom_acquisition_duration_report.py <root_folder>

Only reads DICOM headers (stops before PixelData), so it's fast and safe on large series.
"""
import os
import sys
import struct
import json
from collections import defaultdict

EXPLICIT_LONG_VRS = {"OB", "OW", "OF", "SQ", "UT", "UN", "OD", "OL", "UC", "UR"}

# (group, element) -> human-readable DICOM keyword.
TAG_DICTIONARY = {
    (0x0008, 0x0018): "SOPInstanceUID",
    (0x0008, 0x0020): "StudyDate",
    (0x0008, 0x0021): "SeriesDate",
    (0x0008, 0x0022): "AcquisitionDate",
    (0x0008, 0x0023): "ContentDate",
    (0x0008, 0x0012): "InstanceCreationDate",
    (0x0008, 0x0013): "InstanceCreationTime",
    (0x0008, 0x0030): "StudyTime",
    (0x0008, 0x0031): "SeriesTime",
    (0x0008, 0x0032): "AcquisitionTime",
    (0x0008, 0x0033): "ContentTime",
    (0x0008, 0x002A): "AcquisitionDateTime",
    (0x0008, 0x0060): "Modality",
    (0x0008, 0x0070): "Manufacturer",
    (0x0008, 0x1090): "ManufacturerModelName",
    (0x0008, 0x103E): "SeriesDescription",
    (0x0008, 0x0008): "ImageType",
    (0x0018, 0x1150): "ExposureTime",
    (0x0018, 0x1151): "XRayTubeCurrent",
    (0x0018, 0x0060): "KVP",
    (0x0018, 0x1242): "ActualFrameDuration",
    (0x0018, 0x1060): "TriggerTime",
    (0x0018, 0x9074): "FrameAcquisitionDateTime",
    (0x0018, 0x9151): "FrameReferenceDateTime",
    (0x0018, 0x1063): "FrameTime",
    (0x0020, 0x000D): "StudyInstanceUID",
    (0x0020, 0x000E): "SeriesInstanceUID",
    (0x0020, 0x0011): "SeriesNumber",
    (0x0020, 0x0013): "InstanceNumber",
    (0x0028, 0x0008): "NumberOfFrames",
    (0x0043, 0x104E): "DurationOfXrayOn",       # GE private, CT
    (0x0009, 0x106D): "GehcPetAcquisitionDuration",  # GEHC private, NM/PET
    (0x0054, 0x0016): "RadiopharmaceuticalInformationSequence",
    (0x0018, 0x1078): "RadiopharmaceuticalStartDateTime",
    (0x0018, 0x1072): "RadiopharmaceuticalStartTime",
}

# Keywords AcquisitionDurationCapture actually consumes, and the precedence order it
# tries them in (mirrors AcquisitionDurationCapture.parseAcquisitionDateTime).
ACQUISITION_TIME_PRECEDENCE = [
    ("AcquisitionDateTime", ("AcquisitionDateTime",)),
    ("AcquisitionDate+AcquisitionTime", ("AcquisitionDate", "AcquisitionTime")),
]

# Other date/time keywords worth surfacing as informational context (not used by the
# real resolver -- just helps spot "this vendor actually varies ContentTime per slice
# but not AcquisitionTime" type situations).
INFORMATIONAL_TIME_KEYWORDS = [
    "ContentDate", "ContentTime", "SeriesDate", "SeriesTime",
    "InstanceCreationDate", "InstanceCreationTime",
    "FrameAcquisitionDateTime", "TriggerTime", "FrameReferenceDateTime", "FrameTime",
]

TAG_LOOKUP_TARGETS = set(TAG_DICTIONARY.keys())


def read_file_tags(path):
    with open(path, "rb") as f:
        data = f.read()

    if len(data) < 132 or data[128:132] != b"DICM":
        return None

    pos = 132
    out = {}
    private_creators = defaultdict(dict)

    def read_explicit(pos):
        group, elem = struct.unpack_from("<HH", data, pos)
        pos += 4
        vr = data[pos:pos + 2].decode("ascii", "replace")
        pos += 2
        if vr in EXPLICIT_LONG_VRS:
            pos += 2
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

    transfer_syntax = "1.2.840.10008.1.2.1"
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

    while pos < len(data) - 8:
        try:
            if implicit:
                group, elem, vr, length, new_pos = read_implicit(pos)
            else:
                group, elem, vr, length, new_pos = read_explicit(pos)
        except struct.error:
            break

        if (group, elem) == (0x7FE0, 0x0010):
            break

        if length == 0xFFFFFFFF:
            delimiter = struct.pack("<HH", 0xFFFE, 0xE0DD)
            idx = data.find(delimiter, new_pos)
            if idx == -1:
                break
            pos = idx + 8
            continue

        value_bytes = data[new_pos:new_pos + length]
        pos = new_pos + length

        if 0x0010 <= elem <= 0x00FF and group % 2 == 1:
            private_creators[group][elem] = value_bytes.decode("ascii", "replace").strip(" \x00")

        if (group, elem) in TAG_LOOKUP_TARGETS:
            name = TAG_DICTIONARY[(group, elem)]
            out[name] = value_bytes.decode("ascii", "replace").strip(" \x00")

    out["__private_creators__"] = {g: dict(v) for g, v in private_creators.items()}
    out["__transfer_syntax__"] = transfer_syntax
    return out


def find_dataset_folders(root):
    """Every directory that directly contains at least one .dcm file."""
    found = []
    for dirpath, _, filenames in os.walk(root):
        if any(fn.lower().endswith(".dcm") for fn in filenames):
            found.append(dirpath)
    return sorted(found)


def analyze_folder(folder):
    series = defaultdict(list)
    errors = []
    files = [f for f in sorted(os.listdir(folder)) if f.lower().endswith(".dcm")]
    for fn in files:
        path = os.path.join(folder, fn)
        try:
            tags = read_file_tags(path)
        except Exception as e:
            errors.append((fn, repr(e)))
            continue
        if tags is None:
            errors.append((fn, "no DICM preamble (not a standard DICOM file)"))
            continue
        if "__error__" in tags:
            errors.append((fn, tags["__error__"]))
            continue
        suid = tags.get("SeriesInstanceUID", "UNKNOWN_SERIES")
        series[suid].append((fn, tags))

    series_reports = []
    for suid, items in series.items():
        first = items[0][1]
        n = len(items)

        # Which keyword actually supplies a usable per-instance acquisition timestamp,
        # following AcquisitionDurationCapture's own precedence.
        acq_source_used = "NONE - no usable acquisition timestamp found"
        distinct_values = set()
        usable_count = 0
        for label, keywords in ACQUISITION_TIME_PRECEDENCE:
            count = 0
            values = set()
            for _, t in items:
                vals = [t.get(k) for k in keywords]
                if all(vals):
                    count += 1
                    values.add("".join(vals)[:14])
            if count > 0:
                acq_source_used = f"{label} ({count}/{n} instances usable, {len(values)} distinct timestamp(s))"
                usable_count = count
                distinct_values = values
                break

        availability = {}
        for keyword in ["AcquisitionDateTime", "AcquisitionDate", "AcquisitionTime",
                        "ExposureTime", "XRayTubeCurrent", "KVP", "ActualFrameDuration",
                        "DurationOfXrayOn", "GehcPetAcquisitionDuration",
                        "RadiopharmaceuticalStartDateTime", "RadiopharmaceuticalStartTime"]:
            count = sum(1 for _, t in items if t.get(keyword))
            availability[keyword] = f"{count}/{n} instances"

        informational_time_tags = {}
        for keyword in INFORMATIONAL_TIME_KEYWORDS:
            count = sum(1 for _, t in items if t.get(keyword))
            if count > 0:
                sample_values = sorted({t.get(keyword) for _, t in items if t.get(keyword)})[:5]
                informational_time_tags[keyword] = {
                    "present_in": f"{count}/{n} instances",
                    "distinct_values_sample": sample_values,
                }

        creators_0009 = set()
        for _, t in items:
            creators_0009.update(t.get("__private_creators__", {}).get(0x0009, {}).values())

        series_reports.append({
            "SeriesInstanceUID": suid,
            "Modality": first.get("Modality", "?"),
            "SeriesDescription": first.get("SeriesDescription"),
            "Manufacturer": first.get("Manufacturer"),
            "ManufacturerModelName": first.get("ManufacturerModelName"),
            "NumInstances": n,
            "AcquisitionTimestampSource_asUsedByCapture": acq_source_used,
            "TagAvailability_usedByAcquisitionDurationFeature": availability,
            "OtherDateTimeTags_informationalOnly_notUsedByResolver": informational_time_tags,
            "PrivateCreators_group0009": sorted(creators_0009),
        })

    return {
        "folder": folder,
        "num_dcm_files": len(files),
        "num_series": len(series),
        "parse_errors": errors,
        "series": series_reports,
    }


def write_report(folder, report):
    json_path = os.path.join(folder, "acquisition_duration_availability_report.json")
    txt_path = os.path.join(folder, "acquisition_duration_availability_report.txt")

    with open(json_path, "w") as f:
        json.dump(report, f, indent=2)

    lines = []
    lines.append(f"Acquisition-duration tag availability report for: {folder}")
    lines.append(f"  .dcm files scanned: {report['num_dcm_files']}   Series found: {report['num_series']}")
    if report["parse_errors"]:
        lines.append(f"  Parse errors: {len(report['parse_errors'])}")
        for fn, err in report["parse_errors"][:10]:
            lines.append(f"    - {fn}: {err}")
    lines.append("")
    for s in report["series"]:
        lines.append(f"Series {s['SeriesInstanceUID']}")
        lines.append(f"  Modality: {s['Modality']}   Manufacturer: {s['Manufacturer']} / {s['ManufacturerModelName']}")
        lines.append(f"  Description: {s['SeriesDescription']}   Instances: {s['NumInstances']}")
        lines.append(f"  Acquisition timestamp actually used (per capture precedence): "
                      f"{s['AcquisitionTimestampSource_asUsedByCapture']}")
        lines.append("  Tags used by the acquisition-duration feature:")
        for k, v in s["TagAvailability_usedByAcquisitionDurationFeature"].items():
            lines.append(f"    - {k}: {v}")
        if s["OtherDateTimeTags_informationalOnly_notUsedByResolver"]:
            lines.append("  Other date/time tags present (informational only, not used by the resolver):")
            for k, v in s["OtherDateTimeTags_informationalOnly_notUsedByResolver"].items():
                lines.append(f"    - {k}: {v['present_in']}, sample values: {v['distinct_values_sample']}")
        if s["PrivateCreators_group0009"]:
            lines.append(f"  Private creators seen in group (0009,xxxx): {s['PrivateCreators_group0009']}")
        lines.append("")

    with open(txt_path, "w") as f:
        f.write("\n".join(lines))

    return json_path, txt_path


def main(root):
    folders = find_dataset_folders(root)
    if not folders:
        print(f"No .dcm files found under {root}")
        return

    print(f"Found {len(folders)} folder(s) containing .dcm files under {root}\n")
    for folder in folders:
        report = analyze_folder(folder)
        json_path, txt_path = write_report(folder, report)
        print(f"=== {folder} ===")
        print(f"  {report['num_dcm_files']} files, {report['num_series']} series -> wrote:")
        print(f"    {txt_path}")
        print(f"    {json_path}")
        for s in report["series"]:
            print(f"  - {s['Modality']} series {s['SeriesInstanceUID'][-12:]}: "
                  f"{s['AcquisitionTimestampSource_asUsedByCapture']}")
        print()


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    main(root)
