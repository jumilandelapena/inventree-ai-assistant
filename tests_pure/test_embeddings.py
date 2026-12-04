from inventree_ai import embeddings

RESISTOR_100K = 1
RESISTOR_10K = 2
CAPACITOR = 3
SCREW = 4


def build() -> embeddings.Index:
    """A tiny inventory: name counts three times as much as the description."""
    return embeddings.Index({
        RESISTOR_100K: embeddings.embed([
            ('R_100K_0603_1%', 3),
            ('100K resistor in 0603 SMD package', 1),
        ]),
        RESISTOR_10K: embeddings.embed([
            ('R_10K_0805_1%', 3),
            ('10K resistor in 0805 SMD package', 1),
        ]),
        CAPACITOR: embeddings.embed([
            ('C_100nF_0603', 3),
            ('100nF capacitor in 0603 SMD package', 1),
        ]),
        SCREW: embeddings.embed([
            ('M3x10 screw', 3),
            ('Stainless steel socket head cap screw', 1),
        ]),
    })  # fmt: skip


def test_singular():
    assert embeddings.singular('resistors') == 'resistor'
    assert embeddings.singular('assemblies') == 'assembly'
    # Words that only look plural are left alone.
    assert embeddings.singular('glass') == 'glass'
    assert embeddings.singular('bus') == 'bus'
    assert embeddings.singular('axis') == 'axis'


def test_keywords_join_a_number_to_its_unit():
    assert embeddings.keywords('5 V regulators in SOT-23') == ['5v', 'regulator', 'sot-23']


def test_keywords_expand_short_forms_and_drop_repeats():
    assert embeddings.keywords('100 nF caps in 0603') == ['100nf', 'capacitor', '0603']
    assert embeddings.keywords('cap capacitor caps') == ['capacitor']


def test_terms_cover_the_spellings_of_a_package():
    found = embeddings.term_set('5 V regulator in SOT-23')
    assert {'5v', 'regulator', 'sot-23', 'sot23', 'sot'} <= found
    # Stop words carry no meaning.
    assert 'in' not in found


def test_terms_split_a_joined_value_and_add_the_synonym():
    found = embeddings.term_set('100nF caps')
    assert {'100nf', '100', 'capacitor'} <= found


def test_underscores_separate_words():
    assert {'r', '100k', '0603', '1%'} <= embeddings.term_set('R_100K_0603_1%')


def test_bucket_is_stable_and_in_range():
    # crc32 does not change between processes, unlike hash().
    assert embeddings.bucket('resistor') == embeddings.bucket('resistor')
    assert embeddings.bucket('resistor') != embeddings.bucket('capacitor')
    assert 0 <= embeddings.bucket('resistor') < embeddings.BUCKETS


def test_embed_is_deterministic_and_weights_fields():
    fields = [('R_100K_0603_1%', 3.0), ('100K resistor', 1.0)]
    assert embeddings.embed(fields) == embeddings.embed(list(fields))
    light = embeddings.embed([('resistor', 1.0)])
    heavy = embeddings.embed([('resistor', 3.0)])
    index = embeddings.bucket('resistor')
    assert heavy[index] > light[index]


def test_a_repeated_term_adds_less_each_time():
    once = embeddings.embed_text('resistor')
    many = embeddings.embed_text('resistor ' * 50)
    index = embeddings.bucket('resistor')
    assert once[index] < many[index] < 10 * once[index]


def test_empty_text_gives_an_empty_vector():
    assert embeddings.embed_text('') == {}
    assert embeddings.embed([(None, 1.0)]) == {}


def test_pack_and_unpack_round_trip():
    vector = embeddings.embed_text('100nF capacitor 0603')
    packed = embeddings.pack(vector)
    assert packed == sorted(packed)
    assert embeddings.unpack(packed) == vector


def test_search_puts_the_matching_part_first():
    index = build()
    found = index.search(embeddings.embed_text('100 nF caps in 0603'), 5)
    assert found[0][0] == CAPACITOR
    scores = [score for _key, score in found]
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 < score <= 1.0 for score in scores)


def test_a_record_is_most_similar_to_itself():
    index = build()
    vector = index.vectors[CAPACITOR]
    assert index.score(vector, CAPACITOR) > 0.999


def test_similar_leaves_the_record_itself_out():
    index = build()
    found = index.similar(RESISTOR_100K, 5)
    keys = [key for key, _score in found]
    assert RESISTOR_100K not in keys
    assert keys[0] == RESISTOR_10K


def test_similar_of_an_unknown_record_is_empty():
    assert build().similar(999) == []


def test_minimum_exclude_and_only_narrow_the_search():
    index = build()
    query = embeddings.embed_text('resistor 0603')
    assert all(score > 0.3 for _key, score in index.search(query, 5, minimum=0.3))
    assert RESISTOR_100K not in dict(index.search(query, 5, exclude=[RESISTOR_100K]))
    assert set(dict(index.search(query, 5, only=[RESISTOR_10K, SCREW]))) <= {RESISTOR_10K, SCREW}
    # An id that is not indexed is ignored, not an error.
    assert index.search(query, 5, only=[999]) == []


def test_limit_is_respected():
    assert len(build().search(embeddings.embed_text('smd package'), 2)) == 2


def test_coverage_is_the_share_of_the_query_that_is_found():
    index = build()
    query = embeddings.embed_text('100nF capacitor 0603')
    assert index.coverage(query, CAPACITOR) > index.coverage(query, RESISTOR_100K) > 0
    assert index.coverage(query, SCREW) < 0.2
    assert index.coverage(embeddings.embed_text('zzzqqq'), CAPACITOR) == 0.0
    assert index.coverage({}, CAPACITOR) == 0.0


def test_lookup_finds_a_short_query_in_a_long_record():
    index = build()
    found = index.lookup(embeddings.embed_text('resistor'), 5)
    assert {key for key, _score in found[:2]} == {RESISTOR_100K, RESISTOR_10K}
    assert index.lookup(embeddings.embed_text('zzzqqq xyzzy'), 5) == []


def test_ties_are_broken_by_key():
    same = embeddings.embed_text('blue paint')
    index = embeddings.Index({7: dict(same), 3: dict(same), 5: dict(same)})
    assert [key for key, _score in index.search(same, 5)] == [3, 5, 7]
    assert [key for key, _score in index.lookup(same, 5)] == [3, 5, 7]


def test_rare_terms_count_for_more_than_common_ones():
    vectors = {key: embeddings.embed_text(f'smd part number {key}') for key in range(1, 20)}
    vectors[50] = embeddings.embed_text('smd max232 transceiver')
    index = embeddings.Index(vectors)
    found = index.search(embeddings.embed_text('smd max232'), 3)
    assert found[0][0] == 50
    assert found[0][1] > 2 * found[1][1]


def test_an_empty_index_answers_nothing():
    index = embeddings.Index({})
    assert len(index) == 0
    assert index.search(embeddings.embed_text('resistor'), 5) == []
    assert index.lookup(embeddings.embed_text('resistor'), 5) == []
