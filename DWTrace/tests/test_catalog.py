from pathlib import Path
import pytest
from app.sql_catalog import inserts, Catalog
from app.graph import translator_graph
from app.source_evidence import SourceEvidence
from app.config import DICTIONARIES_ROOT


def test_sql_data_handles_escapes_comments_and_delimiters():
    text = "INSERT INTO `translator` (`ID`,`CODE`) VALUES (0,'a,b;()'), -- comment\n(1,'Patient\\'s'), (2,'back\\\\slash'), (3,NULL);"
    parsed = list(inserts(text, {'translator'}))
    assert [r[1]['CODE'] for r in parsed] == ['a,b;()', "Patient's", 'back\\slash', None]
    assert parsed[-1][2] == 2


def test_sql_rejects_unparsed_expressions():
    with pytest.raises(ValueError):
        list(inserts('INSERT INTO `translator` (`ID`) VALUES (NOW());', {'translator'}))


@pytest.fixture(scope='module')
def catalog():
    if not (DICTIONARIES_ROOT / 'src/main/resources/thesaurus.sql').exists():
        pytest.skip('Source dictionaries not available')
    return Catalog(DICTIONARIES_ROOT)


def test_parent_zero_and_override_resolution(catalog):
    translator = catalog.find('SR_997_CT_GENERIC')
    assert translator
    chain = catalog.chain(translator['ID'])
    assert chain[-1]['ID'] == 0
    effective = catalog.mappings(translator['ID'])
    assert len(effective) == len({r['name'] for r in effective})
    assert any(m['inherited'] for m in effective)
    ctdi = next(m for m in effective if m['name'] == 'Mean CTDIvol')
    assert ctdi['owner'] == translator['CODE']
    assert ctdi['path'] == 'CT Acquisition/CT Dose/Mean CTDIvol'
    assert catalog.evidence(ctdi['id'])['line'] > 0


def test_graph_edges_resolve_and_field_dependencies_are_real(catalog):
    source = SourceEvidence()
    for field in [None, 'Mean CTDIvol', 'Computed Scan Options']:
        graph = translator_graph(catalog, source, 4, field)
        ids = {n['id'] for n in graph['nodes']}
        assert len(ids) == len(graph['nodes'])
        assert all(e['source'] in ids and e['target'] in ids for e in graph['edges'])
    graph = translator_graph(catalog, source, 4, 'Computed Scan Options')
    assert any(n['label'] == 'Scan Options' for n in graph['nodes'])


def test_curated_sources_exist_and_anchors_resolve():
    evidence = SourceEvidence()
    if not evidence.records:
        pytest.skip('DoseWatch source not available')
    from app.source_evidence import SPECS
    assert set(SPECS) <= set(evidence.records)
    assert 'SpiralSerie.meanCtdiVol' in evidence.targets['Mean CTDIvol']['targets']
