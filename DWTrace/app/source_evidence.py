"""Curated entry points with evidence resolved against the current checkout."""
import hashlib
import json
import re
from app.config import SOURCE_ROOT

TRANSLATOR = 'dosewatch/Libs/DoseWatchTranslator/src/main/java/com/serphydose/dosewatchtranslator/'
CORE = 'dosewatch/DoseWatch/DoseWatch-core-ejb/src/main/java/com/serphydose/core/computations/'
DEID = 'commons/SerphyCommons/src/main/java/com/serphydose/serphycommons/deid/'
DUKE = 'dosewatch/Libs/OrganDose/src/main/java/com/ge/health/services/dose/dosewatch/organdose/computationmethods/dukev3/DukeMethodV3.java'
SDM = 'dosewatch/Libs/SkinDoseMap/src/main/java/com/ge/health/services/dose/dosewatch/sdm/SdmComputationJoml.java'

SPECS = {
    'inheritance': (TRANSLATOR + 'beans/TranslatedDicomDataProducer.java', 'private TranslatorElement getByElemName', 35),
    'dicom-parser': (TRANSLATOR + 'utils/DicomParsingUtils.java', 'ret = AttributesUtils.getString', 12),
    'sr-parser': (TRANSLATOR + 'utils/DicomParsingUtils.java', 'String valueType = AttributesUtils.getString', 65),
    'filter': ('SerphyLink/SerphyLink-ejb/src/main/java/com/serphydose/link/services/DicomInstanceMetadataFilteringService.java', 'boolean isEligible =', 15),
    'export': ('SerphyLink/SerphyLink-ejb/src/main/java/com/serphydose/link/services/ExportImagesService.java', 'public void exportDICOMStudy', 18),
    'deid-rules': (DEID + 'ExtractorRule.java', '* D - replace', 23),
    'deid-profile': (DEID + 'ProfileDicom.java', 'private void constructTagRule', 28),
    'duke': (DUKE, 'public DoseEstimateGroup compute', 110),
    'duke-trigger': (DUKE, 'public boolean isEventTriggeringComputation', 13),
    'water': (CORE + 'waterequivalent/WaterEquivalentComputationManager.java', 'double area = numberOfPixels', 18),
    'water-flow': (CORE + 'waterequivalent/WaterEquivalentComputationManager.java', 'public void computeWaterEquivalentForStudy', 70),
    'water-trigger': (CORE + 'waterequivalent/WaterEquivalentComputationManager.java', 'public boolean isEventTriggeringComputation', 12),
    'skin': (SDM, 'public SkinDoseMapResults compute', 60),
    'skin-inputs': (SDM, 'Float voltage =', 28),
    'rescale': ('dosewatch/Libs/DoseWatchImage/src/main/java/com/serphydose/image/operator/Rescale.java', 'Tag.RescaleIntercept', 18),
    'pixel-spacing': ('commons/SerphyEntities/src/main/java/com/serphydose/computations/ssde/beans/PixelSpacing.java', 'Tag.PixelSpacing', 18),
}


class SourceEvidence:
    def __init__(self):
        self.records = {}
        self.targets = {}
        for key, (path, anchor, size) in SPECS.items():
            file = SOURCE_ROOT / path
            if not file.is_file():
                continue
            content = file.read_text(encoding='utf-8-sig')
            lines = content.splitlines()
            found = next((i for i, line in enumerate(lines) if anchor in line), None)
            if found is None:
                continue
            self.records[key] = {'id': key, 'title': file.stem, 'repository': 'dosewatch-all',
                                 'path': path, 'line': found + 1, 'kind': 'source code',
                                 'excerpt': '\n'.join(lines[found:found + size]),
                                 'sha256': hashlib.sha256(content.encode()).hexdigest()[:16]}
        # FieldMapping annotations are the authoritative bridge from translator names
        # to DoseWatch entity properties. Preserve the annotation as evidence.
        field_path = TRANSLATOR + 'impl/FieldMapping.java'
        file = SOURCE_ROOT / field_path
        if file.exists():
            content = file.read_text(encoding='utf-8-sig')
            pattern = re.compile(r'@AppliesTo\((.*?)\)\s*public static final String\s+(\w+)\s*=\s*("(?:\\.|[^"\\])*")\s*;', re.S)
            for match in pattern.finditer(content):
                targets = re.findall(r'@Target\(\s*targetClass\s*=\s*(\w+)\.class\s*,\s*field\s*=\s*"([^"]+)"', match[1])
                if not targets:
                    continue
                try:
                    name = json.loads(match[3])
                except ValueError:
                    continue
                key = 'field:' + match[2]
                existing = self.targets.setdefault(name, {'targets': [], 'evidence': key, 'evidence_ids': []})
                existing['targets'] = list(dict.fromkeys(existing['targets'] + [f'{cls}.{prop}' for cls, prop in targets]))
                existing['evidence_ids'].append(key)
                self.records[key] = {'id': key, 'title': 'Field mapping · ' + name, 'repository': 'dosewatch-all',
                                     'path': field_path, 'line': content.count('\n', 0, match.start()) + 1,
                                     'kind': 'entity field mapping', 'excerpt': match[0]}

    def algorithms(self):
        return [
            {'id': 'duke', 'label': 'Duke organ dose', 'modality': 'CT',
             'description': 'Series-level organ dose estimation using CTDIvol, SSDE, anatomical landmarks and XCAT models.',
             'inputs': ['Mean CTDIvol', 'Protocol Name', "Patient's Sex", 'Pixel Spacing'],
             'derived_inputs': ['SSDE result', 'Effective diameter', 'Duke category', 'LAT localizer', 'Anatomical stages', 'XCAT / TRM reference data'],
             'outputs': ['Absorbed organ dose', 'Equivalent organ dose', 'Effective dose'],
             'conditions': ['Eligible CT series and patient sex', 'Protocol and Duke category present', 'SSDE and anatomical stage results available', 'Effective diameter ≤ 50 cm'],
             'events': ['STUDY_RECEIVED', 'TARGET_REGION_CHANGED', 'ORGAN_DOSE_DUKE_TRIGGERED'],
             'evidence': ['duke', 'duke-trigger'], 'connection_kind': 'curated source dependency'},
            {'id': 'water', 'label': 'Water equivalent / SSDE', 'modality': 'CT',
             'description': 'Uses DICOM images, rescaling, pixel spacing and contour information to derive water equivalent measurements for SSDE.',
             'inputs': ['Pixel Spacing', 'Rescale Slope', 'Rescale Intercept', 'Slice Location'],
             'derived_inputs': ['Pixel data', 'Patient contour', 'LAT / AP localizer', 'Slice retrieval state', 'Device / computation settings'],
             'outputs': ['Water equivalent diameter', 'SSDE TG-220', 'Device water equivalent SSDE'],
             'conditions': ['CT workflow', 'Required images retrieved', 'Workflow ready to compute SSDE'],
             'events': ['STUDY_RECEIVED'], 'evidence': ['water', 'water-flow', 'water-trigger', 'rescale', 'pixel-spacing'],
             'connection_kind': 'curated source dependency'},
            {'id': 'skin', 'label': 'Skin dose map', 'modality': 'XA',
             'description': 'Combines irradiation series with a patient phantom, geometry, filtration, energy and calibration data into a skin dose map.',
             'inputs': ['Entrance Dose', 'Entrance Dose in mGy', 'Entrance Dose Serie', 'KVP', 'Filter Material', 'Filter Thickness Maximum'],
             'derived_inputs': ['Patient head position', 'Table offsets', 'FOV', 'Phantom', 'Beam energy lookup', 'Calibration / correction factors'],
             'outputs': ['Skin dose per tile', 'Cumulative skin dose map'],
             'conditions': ['XA study business object', 'Series entrance dose above minimum threshold', 'Device and phantom information available'],
             'events': ['See calling workflow; trigger coverage pending'], 'evidence': ['skin', 'skin-inputs'],
             'connection_kind': 'curated source dependency'},
        ]

    def search(self, query):
        words = re.findall(r'[a-z0-9]+', query.lower())
        ranked = []
        for item in self.records.values():
            text = (item['title'] + ' ' + item['excerpt']).lower()
            score = sum(word in text for word in words if len(word) > 2)
            if score:
                ranked.append((score, item))
        return [item for _, item in sorted(ranked, key=lambda v: -v[0])[:6]]
