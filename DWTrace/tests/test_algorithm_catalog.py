from types import SimpleNamespace
from app.algorithm_catalog import AlgorithmCatalog, code_only
from app.source_evidence import CORE


def test_algorithm_index_excludes_comments_and_strings_and_labels_candidates(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp('src')
    source = tmp_path / CORE / 'ssde' / 'Example.java'
    source.parent.mkdir(parents=True)
    source.write_text('''class Example {
        // Tag.PatientName is only a comment
        String text = "Tag.PatientID";
        void compute() {
            attributes.getDouble(Tag.KVP);
            series.getMeanCtdiVol();
        }
    }''')
    catalog = SimpleNamespace(elements={}, translators={}, dictionary={})
    evidence = SimpleNamespace(records={}, targets={'Mean CTDIvol': {'targets': ['SpiralSerie.meanCtdiVol']}}, algorithms=lambda: [])
    result = AlgorithmCatalog(tmp_path, catalog, evidence)
    detail = result.detail('core-ssde')
    assert [t['keyword'] for t in detail['direct_tags']] == ['KVP']
    assert detail['direct_tags'][0]['tag'] == '00180060'
    assert detail['inputs'][0]['name'] == 'Mean CTDIvol'
    assert 'candidate' in detail['inputs'][0]['confidence']
    for reference in detail['direct_tags'][0]['evidence']:
        assert reference in evidence.records


def test_code_filter_preserves_source_line_numbers():
    text = 'a(); // Tag.KVP\n/* two\nlines */ b("http://example");'
    result = code_only(text)
    assert result.count('\n') == text.count('\n')
    assert 'a();' in result and 'b(' in result
    assert 'Tag.KVP' not in result
