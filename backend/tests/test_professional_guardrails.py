from app.services import interview_director, ai_service, integrity_service


def test_followup_fragment_is_rejected():
    q=interview_director.validate_followup('Must be simpler than', 'Name one advantage of a decision tree.')
    assert q.endswith('?') and 'must be simpler' not in q.lower() and len(q.split()) >= 5


def test_clarification_is_not_scored_offline(monkeypatch):
    monkeypatch.setattr(ai_service, '_client', None)
    result=ai_service.evaluate_turn('Which technical skill are you most confident in?', 'Can you say what type of technique?', 'ml_basics')
    assert result['score'] is None
    assert result['correctness']=='not_evaluated'


def test_decision_tree_answer_gets_concept_evidence(monkeypatch):
    monkeypatch.setattr(ai_service, '_client', None)
    result=ai_service.evaluate_turn('Name one advantage of a decision tree.', 'It is easy to interpret and works like a white box model.', 'algorithms_and_application')
    assert result['score'] >= 7
    details=result['evaluation_details']
    assert details['detected_concepts']
    assert 'easy to interpret' in details['detected_concepts'] or 'white box' in details['detected_concepts']


def test_irrelevant_long_answer_not_automatically_high(monkeypatch):
    monkeypatch.setattr(ai_service, '_client', None)
    result=ai_service.evaluate_turn('Name one advantage of a decision tree.', 'I enjoy machine learning projects and I work hard every day and I like technology because it is useful for students and companies.', 'algorithms_and_application')
    assert result['score'] <= 4
    assert result['correctness']=='incorrect'


def test_voice_continuity_detects_large_profile_shift():
    class E:
        mean_energy=25.0; dominant_frequency=200.0; spectral_centroid=1200.0; pitch_variance=5000.0
    # duration_seconds must reflect a real answer (>= the minimum-sample gate)
    # or the check correctly refuses to compare at all -- see
    # test_voice_continuity_skips_very_short_samples below.
    result=integrity_service.verify_voice_continuity({'mean_energy':90.0,'dominant_frequency':700.0,'spectral_centroid':4200.0,'pitch_variance':50000.0,'duration_seconds':4.0}, E())
    assert result['status'] in {'review','mismatch'}


def test_voice_continuity_skips_very_short_samples():
    class E:
        mean_energy=25.0; dominant_frequency=200.0; spectral_centroid=1200.0; pitch_variance=5000.0
    # A one-word answer doesn't carry enough audio for a reliable comparison
    # -- it must be treated as inconclusive, never as a mismatch, regardless
    # of how different the (unreliable) numbers look.
    result=integrity_service.verify_voice_continuity({'mean_energy':90.0,'dominant_frequency':700.0,'spectral_centroid':4200.0,'pitch_variance':50000.0,'duration_seconds':0.5}, E())
    assert result['status']=='insufficient_sample'


def test_voice_continuity_tolerates_normal_mic_variation_for_same_speaker():
    class E:
        mean_energy=42.0; dominant_frequency=210.0; spectral_centroid=1350.0; pitch_variance=9.0
    # Same speaker, same rough enrollment profile, but with the kind of
    # everyday drift a live mic produces (slightly louder, slightly noisier)
    # -- this must NOT be flagged. This is the regression test for the "my
    # own voice gets flagged as a mismatch" bug.
    result=integrity_service.verify_voice_continuity({'mean_energy':55.0,'dominant_frequency':240.0,'spectral_centroid':1550.0,'pitch_variance':14.0,'duration_seconds':4.0}, E())
    assert result['status']=='verified'


def test_voice_continuity_has_no_baseline_before_enrollment():
    result=integrity_service.verify_voice_continuity({'mean_energy':50.0,'dominant_frequency':200.0,'spectral_centroid':1300.0,'pitch_variance':10.0,'duration_seconds':4.0}, None)
    assert result['status']=='no_baseline'
    assert result['action']=='continue'


def test_unsupervised_learning_is_not_graded_against_supervised_rubric(monkeypatch):
    # Regression test: 'supervised learning' used to match as a substring of
    # 'unsupervised learning', so a fully correct unsupervised-learning answer
    # was being graded against the wrong (supervised) rubric and scored as
    # incorrect. See interview_director._phrase_in.
    monkeypatch.setattr(ai_service, '_client', None)
    result=ai_service.evaluate_turn(
        'What is unsupervised learning, and where can it be useful?',
        'Unsupervised learning works with data that has no labels and tries to find patterns or groupings, like customer segmentation.',
        'data_and_evaluation',
    )
    assert result['correctness']=='correct'


def test_precision_recall_answer_is_recognized_with_natural_phrasing(monkeypatch):
    monkeypatch.setattr(ai_service, '_client', None)
    result=ai_service.evaluate_turn(
        'What do precision and recall measure?',
        'Precision measures how many predicted positives were actually correct, and recall measures how many actual positives were found by the model.',
        'data_and_evaluation',
    )
    assert result['correctness']=='correct'
