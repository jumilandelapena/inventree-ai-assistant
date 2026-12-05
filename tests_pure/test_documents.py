import base64
import io
from pathlib import Path

import pytest

from inventree_ai import files, tables
from inventree_ai.llm import fixtures, gateway, mock
from inventree_ai.llm import mock_documents as documents
from inventree_ai.llm.schemas import BomMapping, DatasheetValues, LabelReading

DEMO = Path(__file__).resolve().parent.parent / 'demo'


def demo(name: str) -> bytes:
    return (DEMO / name).read_bytes()


# --- the demo files and the fixture table --------------------------------------


@pytest.mark.parametrize('name', sorted(fixtures.DEMO_FILES))
def test_the_fixture_table_knows_the_demo_files(name):
    # If this fails, a demo file was rebuilt: update the hash in fixtures.py.
    assert files.sha256(demo(name)) == fixtures.DEMO_FILES[name]


def test_every_fixture_belongs_to_a_demo_file():
    known = set(fixtures.DEMO_FILES.values())
    tables = (fixtures.DATASHEETS, fixtures.LABELS, fixtures.QUOTES, fixtures.ORDERS)
    assert {digest for table in tables for digest in table} == known


# --- telling file types apart ------------------------------------------------------


def test_the_type_is_read_from_the_bytes_not_the_name():
    assert files.sniff(demo('datasheet-capacitor.pdf')) == 'application/pdf'
    assert files.sniff(demo('label-capacitor.jpg')) == 'image/jpeg'
    assert files.sniff(b'\x89PNG\r\n\x1a\n' + b'0' * 20) == 'image/png'
    assert files.sniff(b'RIFF\x00\x00\x00\x00WEBPVP8 ') == 'image/webp'
    assert files.sniff(b'PK\x03\x04rest') == 'application/zip'
    assert files.sniff(b'Item,Qty\n1,2\n') == ''
    assert files.sniff(b'') == ''


def test_extension():
    assert files.extension('Parts List.XLSX') == 'xlsx'
    assert files.extension('archive.tar.gz') == 'gz'
    assert files.extension('no-extension') == ''
    assert files.extension('') == ''


# --- PDF checks -----------------------------------------------------------------------


def test_the_demo_data_sheet_has_three_pages():
    pytest.importorskip('pypdf')
    assert files.check_pdf(demo('datasheet-capacitor.pdf')) == 3


def test_a_file_that_is_not_a_pdf_is_refused():
    with pytest.raises(files.FileProblem, match='not a PDF'):
        files.check_pdf(demo('label-capacitor.jpg'))
    with pytest.raises(files.FileProblem, match='empty'):
        files.check_pdf(b'')


def test_a_pdf_that_is_too_large_is_refused_not_cut(monkeypatch):
    monkeypatch.setattr(files, 'MAX_PDF_BYTES', 1000)
    with pytest.raises(files.FileProblem, match='The limit is'):
        files.check_pdf(demo('datasheet-capacitor.pdf'))


def test_a_pdf_with_too_many_pages_is_refused(monkeypatch):
    pytest.importorskip('pypdf')
    monkeypatch.setattr(files, 'MAX_PDF_PAGES', 2)
    with pytest.raises(files.FileProblem, match='has 3 pages'):
        files.check_pdf(demo('datasheet-capacitor.pdf'))


def test_a_password_protected_pdf_is_refused():
    pypdf = pytest.importorskip('pypdf')
    pytest.importorskip('cryptography', reason='pypdf needs it to encrypt')
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt('secret')
    out = io.BytesIO()
    writer.write(out)
    with pytest.raises(files.FileProblem, match='password'):
        files.check_pdf(out.getvalue())


def test_a_damaged_pdf_is_left_to_the_api():
    pytest.importorskip('pypdf')
    assert files.check_pdf(b'%PDF-1.7\nthis is not really a pdf') == 0


# --- photos -----------------------------------------------------------------------------


def test_a_photo_is_stored_as_a_jpeg_of_sensible_size():
    image = pytest.importorskip('PIL.Image')
    big = image.new('RGB', (4000, 3000), (200, 40, 40))
    raw = io.BytesIO()
    big.save(raw, 'PNG')
    photo = files.prepare_photo(raw.getvalue())
    assert photo.media_type == 'image/jpeg'
    assert files.sniff(photo.data) == 'image/jpeg'
    assert (photo.width, photo.height) == (2000, 1500)


def test_a_small_photo_is_not_blown_up():
    pytest.importorskip('PIL.Image')
    photo = files.prepare_photo(demo('label-capacitor.jpg'))
    assert (photo.width, photo.height) == (1600, 1200)


def test_the_metadata_of_a_photo_is_dropped():
    image = pytest.importorskip('PIL.Image')
    picture = image.new('RGB', (64, 64), (10, 10, 10))
    exif = picture.getexif()
    exif[0x010F] = 'A phone maker'
    raw = io.BytesIO()
    picture.save(raw, 'JPEG', exif=exif)
    assert b'A phone maker' in raw.getvalue()
    assert b'A phone maker' not in files.prepare_photo(raw.getvalue()).data


def test_a_transparent_picture_gets_a_white_background():
    image = pytest.importorskip('PIL.Image')
    raw = io.BytesIO()
    image.new('RGBA', (32, 32), (0, 0, 0, 0)).save(raw, 'PNG')
    photo = files.prepare_photo(raw.getvalue())
    with image.open(io.BytesIO(photo.data)) as flat:
        assert flat.getpixel((5, 5))[0] > 240


def test_files_that_are_not_pictures_are_refused():
    pytest.importorskip('PIL.Image')
    with pytest.raises(files.FileProblem, match='JPEG, PNG or WebP'):
        files.prepare_photo(demo('datasheet-capacitor.pdf'))
    with pytest.raises(files.FileProblem, match='could not be opened'):
        files.prepare_photo(b'\xff\xd8\xff' + b'not a real jpeg' * 10)
    with pytest.raises(files.FileProblem, match='empty'):
        files.prepare_photo(b'')


# --- spreadsheets ----------------------------------------------------------------------


def test_the_messy_bom_is_read_as_it_is():
    rows = tables.read_rows(demo('bom-messy.csv'), 'csv')
    assert rows[0][0] == 'Widget Controller Board - Bill of Materials'
    assert rows[3] == ['Item', 'Part Number', 'Designators', 'Qty.', 'Remarks', 'Unit cost (USD)']
    assert rows[4][1:4] == ['R_100K_0603_1%', 'R1, R2, R5', '3']
    # Every row has the same number of cells.
    assert {len(row) for row in rows} == {6}


def test_lines_without_a_part_are_left_out():
    rows = tables.read_rows(demo('bom-messy.csv'), 'csv')
    header = tables.titles(rows, 3)
    kept = tables.data_rows(rows, 3, [header.index('Part Number')])
    assert [row[1] for row in kept] == [
        'R_100K_0603_1%',
        'R_10K_0603_1%',
        'C_100nF_0603',
        'C_10uF_0805',
        'MAX232IDR',
    ]


def test_a_tidy_csv_is_written():
    rows = tables.read_rows(demo('bom-messy.csv'), 'csv')
    header = tables.titles(rows, 3)
    kept = tables.data_rows(rows, 3, [1])
    tidy = tables.to_csv(header, kept).decode()
    lines = tidy.splitlines()
    assert lines[0] == 'Item,Part Number,Designators,Qty.,Remarks,Unit cost (USD)'
    assert lines[1] == '1,R_100K_0603_1%,"R1, R2, R5",3,Pull-ups,0.004'
    assert len(lines) == 6
    # Reading it back gives the same table.
    assert tables.read_rows(tidy.encode(), 'csv') == [header, *kept]


def test_titles_are_made_unique_and_never_empty():
    assert tables.titles([['Part', '', 'Qty', 'Part', 'Part']], 0) == [
        'Part',
        'Column 2',
        'Qty',
        'Part (2)',
        'Part (3)',
    ]


def test_samples_show_what_a_column_holds():
    rows = tables.read_rows(demo('bom-messy.csv'), 'csv')
    assert tables.samples(rows, 3, 1) == ['R_100K_0603_1%', 'R_10K_0603_1%', 'C_100nF_0603']


def test_a_tsv_and_a_windows_csv_are_read():
    assert tables.read_rows(b'Part\tQty\nR1\t2\n', 'tsv') == [['Part', 'Qty'], ['R1', '2']]
    # cp1252, as Excel on Windows writes it.
    assert tables.read_rows('Part,Note\nR1,10 k\xb5\n'.encode('cp1252'), 'csv')[1][1] == '10 kµ'
    # A UTF-8 byte order mark is not part of the first title.
    assert tables.read_rows(b'\xef\xbb\xbfPart,Qty\n', 'csv')[0][0] == 'Part'


def test_an_excel_file_is_read():
    openpyxl = pytest.importorskip('openpyxl')
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(['Customer BOM', None, None])
    sheet.append([None, None, None])
    sheet.append(['Part Number', 'Qty', 'RefDes'])
    sheet.append(['R_10K_0603_1%', 2, 'R3, R4'])
    sheet.append(['C_100nF_0603', 6.0, 'C1-C6'])
    out = io.BytesIO()
    book.save(out)
    rows = tables.read_rows(out.getvalue(), 'xlsx')
    assert rows[2] == ['Part Number', 'Qty', 'RefDes']
    # 6.0 in Excel is 6.
    assert rows[4] == ['C_100nF_0603', '6', 'C1-C6']
    assert files.check_table(out.getvalue(), 'bom.xlsx') == 'xlsx'


def test_an_empty_or_unreadable_table_is_refused():
    with pytest.raises(files.FileProblem, match='no lines'):
        tables.read_rows(b'\n\n', 'csv')
    with pytest.raises(files.FileProblem, match='could not be opened'):
        pytest.importorskip('openpyxl')
        tables.read_rows(b'PK\x03\x04 not a workbook', 'xlsx')


def test_table_uploads_are_checked():
    assert files.check_table(b'Part,Qty\n', 'bom.csv') == 'csv'
    with pytest.raises(files.FileProblem, match='CSV, TSV or Excel'):
        files.check_table(b'Part,Qty\n', 'bom.ods')
    # A PDF renamed to .csv is still a PDF.
    with pytest.raises(files.FileProblem, match='not a CSV'):
        files.check_table(demo('datasheet-capacitor.pdf'), 'bom.csv')
    with pytest.raises(files.FileProblem, match='not an Excel'):
        files.check_table(b'Part,Qty\n', 'bom.xlsx')
    with pytest.raises(files.FileProblem, match='empty'):
        files.check_table(b'', 'bom.csv')


def test_the_preview_is_clipped():
    rows = [[f'cell {line} ' + 'x' * 200 for _column in range(40)] for line in range(60)]
    shown = tables.preview(rows)
    assert len(shown) == 25
    assert len(shown[0]) == 30
    assert len(shown[0][0]) == 60


# --- files in a request ---------------------------------------------------------------


def pdf_part() -> gateway.FilePart:
    data = demo('datasheet-capacitor.pdf')
    return gateway.FilePart(gateway.FILE_PDF, 'application/pdf', data, 'sheet.pdf')


def test_a_request_without_files_is_plain_text():
    request = gateway.Request('part_copy', {'name': 'Widget'})
    assert request.content() == request.user_text()


def test_files_come_before_the_text():
    request = gateway.Request('datasheet_values', {'part': {}}, files=(pdf_part(),))
    content = request.content()
    assert [block['type'] for block in content] == ['document', 'text']
    source = content[0]['source']
    assert source['type'] == 'base64'
    assert source['media_type'] == 'application/pdf'
    assert base64.standard_b64decode(source['data']) == demo('datasheet-capacitor.pdf')
    assert content[1]['text'] == request.user_text()


def test_a_picture_is_an_image_block():
    photo = gateway.FilePart(gateway.FILE_IMAGE, 'image/jpeg', demo('label-switch.jpg'))
    block = photo.block()
    assert block['type'] == 'image'
    assert block['source']['media_type'] == 'image/jpeg'


def test_the_input_hash_depends_on_the_file():
    plain = gateway.Request('datasheet_values', {'part': {}})
    with_file = gateway.Request('datasheet_values', {'part': {}}, files=(pdf_part(),))
    other = gateway.FilePart(gateway.FILE_PDF, 'application/pdf', b'%PDF-1.7 other')
    with_other = gateway.Request('datasheet_values', {'part': {}}, files=(other,))
    assert len({plain.input_hash(), with_file.input_hash(), with_other.input_hash()}) == 3


def test_a_given_hash_wins_over_the_bytes():
    part = gateway.FilePart(gateway.FILE_IMAGE, 'image/jpeg', b'scaled down', sha256='abc')
    assert part.digest() == 'abc'
    assert part.summary()['sha256'] == 'abc'
    assert 'data' not in part.summary()
    # The bytes never end up in a log line.
    assert 'scaled down' not in repr(part)


def test_the_anthropic_backend_sends_the_file_blocks():
    class FakeMessages:
        def create(self, **kwargs):
            self.kwargs = kwargs

            class Usage:
                input_tokens = 2000
                output_tokens = 50

            class Block:
                type = 'text'
                text = (
                    '{"about_part": "no", "document_title": "x", "parameters": [], '
                    '"reasoning": "y", "confidence": "high"}'
                )

            class Response:
                content = [Block()]
                stop_reason = 'end_turn'
                usage = Usage()
                model = 'claude-opus-5-5'

            return Response()

    class FakeClient:
        def __init__(self):
            self.beta = type('Beta', (), {'messages': FakeMessages()})()

    client = FakeClient()
    backend = gateway.AnthropicBackend('key', client=client)
    request = gateway.Request('datasheet_values', {'part': {}}, files=(pdf_part(),))
    result = gateway.run(request, gateway.Config(), backend=backend)
    sent = client.beta.messages.kwargs
    assert [block['type'] for block in sent['messages'][0]['content']] == ['document', 'text']
    assert sent['max_tokens'] == 8192
    assert sent['output_config']['effort'] == 'medium'
    assert result.data.about_part == 'no'


# --- mocks -------------------------------------------------------------------------------

CAPACITOR = {'name': 'C_10uF_0805', 'description': 'Ceramic capacitor, 10uF in 0805 SMD package'}
TEMPLATES = [
    {'id': 246, 'name': 'Capacitance', 'units': 'F'},
    {'id': 234, 'name': 'Tolerance', 'units': 'percent'},
    {'id': 245, 'name': 'Voltage', 'units': 'V'},
    {'id': 232, 'name': 'Package', 'current_value': '0603', 'category_default': '0603'},
    {'id': 251, 'name': 'Temperature Coefficient'},
    {'id': 239, 'name': 'Color', 'choices': ['Red', 'Blue']},
    {'id': 253, 'name': 'Animal'},
]


def sheet_facts(part, sha=fixtures.DATASHEET_CAPACITOR, templates=TEMPLATES):
    return {'part': part, 'templates': templates, '_files': [{'sha256': sha, 'name': 'x.pdf'}]}


def test_the_demo_data_sheet_gives_values_with_pages():
    answer = DatasheetValues.model_validate(documents.datasheet_values(sheet_facts(CAPACITOR)))
    assert answer.about_part == 'yes'
    found = {item.template_id: (item.value, item.page) for item in answer.parameters}
    assert found == {
        246: ('10uF', 1),
        234: ('10', 1),
        245: ('25', 1),
        232: ('0805', 1),
        251: ('X7R', 1),
    }
    assert all(item.quote for item in answer.parameters)


def test_a_value_that_is_already_there_is_not_suggested_again():
    templates = [{'id': 232, 'name': 'Package', 'current_value': '0805'}]
    answer = documents.datasheet_values(sheet_facts(CAPACITOR, templates=templates))
    assert answer['parameters'] == []


def test_units_are_written_out_for_a_template_without_units():
    templates = [{'id': 1, 'name': 'Voltage'}, {'id': 2, 'name': 'Length'}]
    answer = documents.datasheet_values(sheet_facts(CAPACITOR, templates=templates))
    assert {item['template_id']: item['value'] for item in answer['parameters']} == {
        1: '25V',
        2: '2.0mm',
    }


def test_a_checkbox_template_gets_true_or_false():
    templates = [{'id': 250, 'name': 'Polarized', 'checkbox': True}]
    answer = documents.datasheet_values(sheet_facts(CAPACITOR, templates=templates))
    assert answer['parameters'][0]['value'] == 'False'


def test_the_data_sheet_of_another_part_is_recognised():
    resistor = {'name': 'R_100K_0603_1%', 'description': '100K resistor in 0603 SMD package'}
    answer = DatasheetValues.model_validate(documents.datasheet_values(sheet_facts(resistor)))
    assert answer.about_part == 'no'
    assert answer.parameters == []
    assert 'KPC0805X106K025' in answer.reasoning


def test_an_unknown_pdf_is_not_guessed_at():
    answer = DatasheetValues.model_validate(
        documents.datasheet_values(sheet_facts(CAPACITOR, sha='0' * 64))
    )
    assert answer.about_part == 'unsure'
    assert answer.parameters == []
    assert 'demo folder' in answer.reasoning


def test_the_demo_labels_are_read():
    capacitor = LabelReading.model_validate(
        documents.label_reading({'_files': [{'sha256': fixtures.LABEL_CAPACITOR}]})
    )
    assert capacitor.readable
    assert capacitor.part_numbers == ['KPC0603X104K050']
    assert capacitor.search_text == '100nF capacitor 0603'
    switch = documents.label_reading({'_files': [{'sha256': fixtures.LABEL_SWITCH}]})
    assert switch['name'] == 'Tactile switch 6x6x5mm SPST-NO'


def test_an_unknown_photo_is_not_readable():
    answer = LabelReading.model_validate(documents.label_reading({'_files': [{'sha256': 'f'}]}))
    assert not answer.readable
    assert answer.part_numbers == []
    assert LabelReading.model_validate(documents.label_reading({})).readable is False


BOM_FIELDS = [
    {'field': 'sub_part', 'label': 'Component', 'lookup_fields': ['pk', 'IPN', 'name']},
    {'field': 'reference', 'label': 'Reference'},
    {'field': 'raw_amount', 'label': 'Amount'},
    {'field': 'note', 'label': 'Note'},
    {'field': 'optional', 'label': 'Optional'},
]


def bom_facts(rows, fields=BOM_FIELDS):
    return {'rows': rows, 'fields': fields}


def test_the_columns_of_the_messy_bom_are_matched():
    rows = tables.preview(tables.read_rows(demo('bom-messy.csv'), 'csv'))
    answer = BomMapping.model_validate(documents.bom_mapping(bom_facts(rows)))
    assert answer.header_row == 3
    assert {(c.column, c.field, c.lookup) for c in answer.columns} == {
        ('Part Number', 'sub_part', 'name'),
        ('Designators', 'reference', ''),
        ('Qty.', 'raw_amount', ''),
        ('Remarks', 'note', ''),
    }
    assert answer.confidence == 'high'
    assert 'Item' in answer.reasoning and 'Unit cost (USD)' in answer.reasoning


def test_the_amount_goes_to_the_field_this_inventree_has():
    fields = [BOM_FIELDS[0], {'field': 'quantity', 'label': 'Quantity'}]
    answer = documents.bom_mapping(bom_facts([['Component', 'Quantity']], fields))
    assert {c['field'] for c in answer['columns']} == {'sub_part', 'quantity'}


def test_an_ipn_column_is_looked_up_by_ipn():
    answer = documents.bom_mapping(bom_facts([['IPN', 'Qty'], ['RES-001', '2']]))
    assert answer['columns'][0] == {'column': 'IPN', 'field': 'sub_part', 'lookup': 'IPN'}


def test_a_field_is_used_only_once():
    answer = documents.bom_mapping(bom_facts([['Part Number', 'Part Name', 'Qty']]))
    components = [c for c in answer['columns'] if c['field'] == 'sub_part']
    assert [c['column'] for c in components] == ['Part Number']
    assert 'Part Name' in answer['reasoning']


def test_a_file_without_a_part_column_gets_low_confidence():
    answer = BomMapping.model_validate(
        documents.bom_mapping(bom_facts([['Colour', 'Price'], ['red', '2']]))
    )
    assert answer.columns == []
    assert answer.confidence == 'low'
    assert BomMapping.model_validate(documents.bom_mapping(bom_facts([]))).columns == []


def test_the_mock_is_told_about_files_but_never_gets_their_bytes():
    seen = {}

    def spy(facts):
        seen.update(facts)
        return documents.label_reading(facts)

    original = mock.mocks

    def patched():
        return {**original(), 'label_reading': spy}

    mock.mocks = patched
    try:
        photo = gateway.FilePart(
            gateway.FILE_IMAGE, 'image/jpeg', b'bytes', 'a.jpg', sha256=fixtures.LABEL_SWITCH
        )
        result = gateway.run(
            gateway.Request('label_reading', {'attached': {'photos': 1}}, files=(photo,)),
            gateway.Config(backend='mock'),
        )
    finally:
        mock.mocks = original
    assert seen['_files'] == [
        {
            'kind': 'image',
            'name': 'a.jpg',
            'media_type': 'image/jpeg',
            'size': 5,
            'sha256': fixtures.LABEL_SWITCH,
        }
    ]
    assert result.data.manufacturer == 'Oriole Switch Co.'
