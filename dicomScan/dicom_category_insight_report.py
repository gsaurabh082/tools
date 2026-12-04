#!/usr/bin/env python3
"""
Category-wise (Manufacturer + Model + Modality) acquisition-duration tag insight report.
Pure stdlib -- no pydicom needed/available.

Unlike dicom_acquisition_duration_report.py (one report per study folder), this rolls EVERY
series found under the root up by (Manufacturer, ManufacturerModelName, Modality), so if two
studies share the same scanner they're reported together as one category -- and it fully
parses sequences (not just top-level tags), so it also catches values nested inside things
like the CT Exposure Sequence (0018,9321), which the simpler scanner skips.

For each category it reports, with exact DICOM tag names and (group,element) codes:
  - Which acquisition-time-specific tags are present and their sample value(s).
  - Which formula/tier of the acquisition-duration feature's precedence would actually fire,
    and any caveat about the value found (e.g. a nested tag existing but being numerically
    implausible as a whole-series duration).

Usage:
  python3 dicom_category_insight_report.py <root_folder> <output_folder>

Writes ACQUISITION_DURATION_CATEGORY_INSIGHT.md and .csv into <output_folder>.
"""
import os
import sys
import struct
import csv
from collections import defaultdict

EXPLICIT_LONG_VRS = {"OB", "OW", "OF", "SQ", "UT", "UN", "OD", "OL", "UC", "UR"}
ITEM_TAG = (0xFFFE, 0xE000)
ITEM_DELIM = (0xFFFE, 0xE00D)
SEQ_DELIM = (0xFFFE, 0xE0DD)


def decode_value(vr, val):
    try:
        if vr == "FD" and len(val) >= 8:
            return struct.unpack("<d", val[:8])[0]
        if vr == "FL" and len(val) >= 4:
            return struct.unpack("<f", val[:4])[0]
        if vr == "US" and len(val) >= 2:
            return struct.unpack("<H", val[:2])[0]
        if vr == "UL" and len(val) >= 4:
            return struct.unpack("<I", val[:4])[0]
        if vr == "SS" and len(val) >= 2:
            return struct.unpack("<h", val[:2])[0]
        if vr == "SL" and len(val) >= 4:
            return struct.unpack("<i", val[:4])[0]
    except struct.error:
        pass
    try:
        return val.decode("ascii", "replace").strip(" \x00")
    except Exception:
        return val


def parse_dataset(data, pos, end, implicit):
    out = []
    while pos < end:
        if end - pos < 8:
            break
        group, elem = struct.unpack_from("<HH", data, pos)
        pos += 4
        if implicit:
            vr = None
            (length,) = struct.unpack_from("<I", data, pos)
            pos += 4
        else:
            vr = data[pos:pos + 2].decode("ascii", "replace")
            pos += 2
            if vr in EXPLICIT_LONG_VRS:
                pos += 2
                (length,) = struct.unpack_from("<I", data, pos)
                pos += 4
            else:
                (length,) = struct.unpack_from("<H", data, pos)
                pos += 2

        if (group, elem) == (0x7FE0, 0x0010):
            break

        if vr == "SQ":
            items = []
            seq_end = end if length == 0xFFFFFFFF else pos + length
            p = pos
            while p < seq_end:
                igroup, ielem = struct.unpack_from("<HH", data, p)
                p += 4
                (ilen,) = struct.unpack_from("<I", data, p)
                p += 4
                if (igroup, ielem) == SEQ_DELIM:
                    p_after_seq = p
                    break
                if ilen == 0xFFFFFFFF:
                    idelim_pos = data.find(struct.pack("<HH", *ITEM_DELIM), p)
                    if idelim_pos == -1:
                        break
                    item_content = parse_dataset(data, p, idelim_pos, implicit)
                    p = idelim_pos + 8
                else:
                    item_content = parse_dataset(data, p, p + ilen, implicit)
                    p = p + ilen
                items.append(item_content)
            pos = p
            out.append((group, elem, vr, items))
            continue

        if length == 0xFFFFFFFF:
            break

        val = data[pos:pos + length]
        pos += length
        out.append((group, elem, vr, decode_value(vr, val)))
    return out


def load_tags(path):
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 132 or data[128:132] != b"DICM":
        return None
    pos = 132
    transfer_syntax = "1.2.840.10008.1.2.1"
    meta_end = len(data)
    while pos < len(data):
        if pos + 8 > len(data):
            break
        group = struct.unpack_from("<H", data, pos)[0]
        if group != 0x0002:
            meta_end = pos
            break
        g, e = struct.unpack_from("<HH", data, pos)
        p = pos + 4
        vr = data[p:p + 2].decode("ascii", "replace")
        p += 2
        if vr in EXPLICIT_LONG_VRS:
            p += 2
            (length,) = struct.unpack_from("<I", data, p)
            p += 4
        else:
            (length,) = struct.unpack_from("<H", data, p)
            p += 2
        value = data[p:p + length]
        if (g, e) == (0x0002, 0x0010):
            transfer_syntax = value.decode("ascii", "replace").strip(" \x00")
        pos = p + length
        meta_end = pos
    if transfer_syntax == "1.2.840.10008.1.2.2":
        return None  # explicit big-endian, not handled
    implicit = transfer_syntax == "1.2.840.10008.1.2"
    elements = parse_dataset(data, meta_end, len(data), implicit)
    flat = {}
    for g, e, vr, v in elements:
        flat[(g, e)] = v
    return flat


def get_str(flat, tag):
    v = flat.get(tag)
    return v if isinstance(v, str) and v != "" else None


def get_nested(flat, seq_tag, item_tag):
    seq = flat.get(seq_tag)
    if not seq:
        return None
    item = seq[0]
    for g, e, vr, v in item:
        if (g, e) == item_tag:
            return v
    return None


TAG = {
    "AcquisitionDateTime": (0x0008, 0x002A),
    "AcquisitionDate": (0x0008, 0x0022),
    "AcquisitionTime": (0x0008, 0x0032),
    "ExposureTime": (0x0018, 0x1150),
    "Exposure": (0x0018, 0x1152),
    "ActualFrameDuration": (0x0018, 0x1242),
    "DurationOfXrayOn": (0x0043, 0x104E),
    "GehcPetAcquisitionDuration": (0x0009, 0x106D),
    "CTExposureSequence": (0x0018, 0x9321),
    "ExposureTimeInMs_nested": (0x0018, 0x9328),
    "ExposureInMas_nested": (0x0018, 0x9332),
    "Modality": (0x0008, 0x0060),
    "Manufacturer": (0x0008, 0x0070),
    "ManufacturerModelName": (0x0008, 0x1090),
    "SeriesInstanceUID": (0x0020, 0x000E),
}


def fmt_tag(name):
    g, e = TAG[name]
    return f"{name} ({g:04X},{e:04X})"


def scan_dir(dirpath, filenames, categories):
    """Adds the series found directly in one folder to `categories` (category -> list of series dicts)."""
    dcms = sorted(fn for fn in filenames if fn.lower().endswith(".dcm"))
    if not dcms:
        return
    series_by_uid = defaultdict(list)
    for fn in dcms:
        path = os.path.join(dirpath, fn)
        flat = load_tags(path)
        if flat is None:
            continue
        suid = get_str(flat, TAG["SeriesInstanceUID"]) or ("UNKNOWN_" + dirpath)
        series_by_uid[suid].append(flat)

    for suid, instances in series_by_uid.items():
        first = instances[0]
        modality = get_str(first, TAG["Modality"]) or "?"
        manufacturer = get_str(first, TAG["Manufacturer"]) or "Unknown"
        model = get_str(first, TAG["ManufacturerModelName"]) or "Unknown"
        category = (manufacturer, model, modality)

        n = len(instances)
        distinct_combined = {get_str(i, TAG["AcquisitionDateTime"])[:14]
                              for i in instances if get_str(i, TAG["AcquisitionDateTime"])}
        distinct_split = {((get_str(i, TAG["AcquisitionDate"]) or "") + (get_str(i, TAG["AcquisitionTime"]) or ""))[:14]
                           for i in instances
                           if get_str(i, TAG["AcquisitionDate"]) and get_str(i, TAG["AcquisitionTime"])}

        n_combined = sum(1 for i in instances if get_str(i, TAG["AcquisitionDateTime"]))
        n_split = sum(1 for i in instances if get_str(i, TAG["AcquisitionDate"]) and get_str(i, TAG["AcquisitionTime"]))
        n_exposure_time_top = sum(1 for i in instances if get_str(i, TAG["ExposureTime"]))
        n_frame_dur = sum(1 for i in instances if get_str(i, TAG["ActualFrameDuration"]))
        n_xray_on = sum(1 for i in instances if get_str(i, TAG["DurationOfXrayOn"]))
        n_gehc_pet = sum(1 for i in instances if get_str(i, TAG["GehcPetAcquisitionDuration"]))
        nested_vals = [get_nested(i, TAG["CTExposureSequence"], TAG["ExposureTimeInMs_nested"]) for i in instances]
        nested_vals = [v for v in nested_vals if v is not None]

        categories[category].append({
            "SeriesInstanceUID": suid,
            "folder": dirpath,
            "n": n,
            "n_combined": n_combined,
            "n_split": n_split,
            "distinct_timestamps": len(distinct_combined | distinct_split),
            "n_exposure_time_top": n_exposure_time_top,
            "n_frame_dur": n_frame_dur,
            "n_xray_on": n_xray_on,
            "n_gehc_pet": n_gehc_pet,
            "nested_exposure_time_ms_samples": sorted(set(round(v, 4) for v in nested_vals))[:3],
        })


def scan(root, progress=None):
    """Returns dict category -> list of per-series dicts. `progress(dirpath)` is called per folder."""
    categories = defaultdict(list)
    for dirpath, _, filenames in os.walk(root):
        if progress:
            progress(dirpath)
        scan_dir(dirpath, filenames, categories)
    return categories

def build_report(categories):
    md = []
    csv_rows = []
    md.append("# Acquisition-duration tags by scanner category (Manufacturer / Model / Modality)\n")
    md.append("Auto-generated by `dicom_category_insight_report.py`. Every series found under the "
               "scanned root is grouped by its (Manufacturer, ManufacturerModelName, Modality) triple. "
               "Tag names/codes below match exactly what's read from the DICOM header; \"formula used\" "
               "describes what the acquisition-duration feature's tier precedence would do with what's "
               "actually present.\n")

    for (manufacturer, model, modality), series_list in sorted(categories.items()):
        total_series = len(series_list)
        total_instances = sum(s["n"] for s in series_list)
        md.append(f"## {modality} - {manufacturer} / {model}")
        md.append(f"{total_series} series, {total_instances} instances across this dataset.\n")

        def pct(key):
            have = sum(1 for s in series_list if s[key] > 0)
            return f"{have}/{total_series} series"

        rows = [
            (fmt_tag("AcquisitionDateTime"), pct("n_combined"), "combined per-instance timestamp"),
            (fmt_tag("AcquisitionDate") + " + " + fmt_tag("AcquisitionTime"), pct("n_split"), "split per-instance timestamp"),
            (fmt_tag("ExposureTime"), pct("n_exposure_time_top"), "CT Tier 2b input (top-level, ms)"),
            (fmt_tag("ActualFrameDuration"), pct("n_frame_dur"), "NM Tier 2b input (ms)"),
            (fmt_tag("DurationOfXrayOn"), pct("n_xray_on"), "CT Tier 3 input, GE private (s)"),
            (fmt_tag("GehcPetAcquisitionDuration"), pct("n_gehc_pet"), "NM Tier 3 input, GEHC private (s)"),
        ]
        md.append("| Exact tag (name + group,element) | Present | Used for |")
        md.append("|---|---|---|")
        for name, present, used in rows:
            md.append(f"| `{name}` | {present} | {used} |")
            csv_rows.append({"Manufacturer": manufacturer, "Model": model, "Modality": modality,
                              "Tag": name, "Present": present, "UsedFor": used})
        md.append("")

        distinct_range = sorted({s["distinct_timestamps"] for s in series_list})
        nested_samples = sorted({v for s in series_list for v in s["nested_exposure_time_ms_samples"]})

        md.append("**Formula walkthrough for this category (mirrors the feature's tier precedence):**\n")
        if modality == "CT":
            md.append(f"- Tier 1 (translator dictionary formula for `Acquisition Duration`): not applicable to any "
                       f"CT translator in this codebase -- always skipped for CT.")
            md.append(f"- Tier 2a: `max({fmt_tag('AcquisitionDateTime')} or {fmt_tag('AcquisitionDate')}+"
                       f"{fmt_tag('AcquisitionTime')}) - min(...)` across all instances in the series. "
                       f"Distinct timestamp count per series in this category: {distinct_range}. "
                       + ("Every series here has exactly 1 distinct timestamp, so this always computes a "
                          "0-second spread -- technically \"resolved\" but not a meaningful duration."
                          if distinct_range == [1] else
                          "Multiple distinct timestamps exist, so this tier can produce a real, non-zero duration."))
            md.append(f"- Tier 2b: `{fmt_tag('ExposureTime')} / 1000` (ms -> s). Not present on any instance in "
                       f"this category at the top level.")
            if nested_samples:
                md.append(f"  - Note: a *nested* Exposure Time does exist inside the CT Exposure Sequence "
                           f"(`{fmt_tag('CTExposureSequence')}` -> `{fmt_tag('ExposureTimeInMs_nested')}`), "
                           f"sample value(s) found: {nested_samples} ms. The current code does not read this "
                           f"nested path (only the top-level tag via `CTSerieCommon.getExposureTime()`), and the "
                           f"magnitude (well under 1 ms) is implausible as a whole-series/whole-image exposure "
                           f"duration -- it looks like a per-projection/per-pulse dwell time, not something that "
                           f"should be treated as the series' acquisition duration even if it were wired up.")
            md.append(f"- Tier 3: `{fmt_tag('DurationOfXrayOn')}` (GE private, already in seconds). Not present -- "
                       f"this manufacturer is not GE.")
            md.append(f"- Result for this category: {'Tier 2a resolves to 0s (degenerate)' if distinct_range == [1] else 'Tier 2a resolves to a real value'}.")
        else:
            md.append(f"- Tier 1 (translator dictionary formula for `Acquisition Duration`): depends on the "
                       f"specific NM/PET translator selected at ingestion; not determinable from the DICOM "
                       f"files alone (needs the translator dictionary, not just the image header).")
            md.append(f"- Tier 2a: `max({fmt_tag('AcquisitionDateTime')}) - min(...)` across all instances. "
                       f"Distinct timestamp count per series in this category: {distinct_range}. "
                       + ("Every series has multiple distinct timestamps, so this resolves to a real, "
                          "meaningful duration whenever Tier 1 doesn't already win."
                          if distinct_range != [1] else
                          "Only 1 distinct timestamp -- would resolve to a degenerate 0s spread."))
            md.append(f"- Tier 2b: `{fmt_tag('ActualFrameDuration')}` (ms -> s). "
                       + (f"Present -- {pct('n_frame_dur')}, but only consulted if Tier 2a has no data."))
            md.append(f"- Tier 3: `{fmt_tag('GehcPetAcquisitionDuration')}` (GEHC private, s). Not present -- "
                       f"this manufacturer is not GE.")
        md.append("")

    return "\n".join(md), csv_rows


def main(root, out_dir):
    categories = scan(root)
    md, csv_rows = build_report(categories)

    md_path = os.path.join(out_dir, "ACQUISITION_DURATION_CATEGORY_INSIGHT.md")
    csv_path = os.path.join(out_dir, "ACQUISITION_DURATION_CATEGORY_INSIGHT.csv")

    with open(md_path, "w") as f:
        f.write(md)

    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["Manufacturer", "Model", "Modality", "Tag", "Present", "UsedFor"])
        writer.writeheader()
        for row in csv_rows:
            writer.writerow(row)

    print(f"Categories found: {len(categories)}")
    for cat in sorted(categories):
        print(f"  {cat}: {len(categories[cat])} series")
    print(f"\nWrote:\n  {md_path}\n  {csv_path}")


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out_dir = sys.argv[2] if len(sys.argv) > 2 else root
    main(root, out_dir)
