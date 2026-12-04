from __future__ import annotations

from ..models import DicomFile


def compare_files(file_a: DicomFile, file_b: DicomFile) -> list[dict]:
    def values(file):
        return {(tag.parent_path, tag.tag, tag.keyword): tag.value for tag in file.tags}
    a, b = values(file_a), values(file_b)
    result = []
    for key in sorted(a.keys() | b.keys()):
        left, right = a.get(key), b.get(key)
        result.append({"parent_path": key[0], "tag": key[1], "keyword": key[2], "file_a": left, "file_b": right, "status": "same" if left == right else "different" if left is not None and right is not None else "only_a" if left is not None else "only_b"})
    return result
