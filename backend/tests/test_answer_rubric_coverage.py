"""Regression guard for the answer-evaluation rubric engine.

This is the "brain" of the product: the scoring shown to a candidate and
recorded on their report. These tests exist so that future rubric edits
(adding a question, tuning a concept list) can't silently regress two things
that were real, user-reported bugs in this codebase:

  1. A question can end up matched against the WRONG rubric because one
     rubric's keywords are a substring of another question's wording (e.g.
     'supervised learning' inside 'unsupervised learning'). See
     interview_director._phrase_in.
  2. A long-but-off-topic answer must not score as "correct" just for being
     wordy (the topical_overlap relevance guard).
"""
import json
import os

import pytest

from app.services import ai_service, interview_director as director

_QUESTIONS_PATH = os.path.join(os.path.dirname(__file__), "..", "app", "data", "questions.json")


def _all_questions() -> list[str]:
    with open(_QUESTIONS_PATH) as fh:
        data = json.load(fh)
    return [q.get("question_text") or q.get("text") for q in data["questions"]]


def test_more_specific_rubric_wins_over_its_generic_counterpart():
    """A narrower key tuple (e.g. 'decision tree' + 'advantage') is expected
    to also satisfy a broader one (e.g. just 'decision tree') -- that overlap
    is intentional layering, not a bug, as long as rubric_for() deterministically
    resolves it to the more specific rubric's concepts. This is what actually
    matters, not whether more than one tuple could structurally match."""
    concepts = director.rubric_for("Name one advantage of a decision tree.")
    assert "interpretable" in concepts or "easy to interpret" in concepts


def test_unrelated_questions_never_cross_match_the_same_rubric():
    """The real bug class this guards against: two DIFFERENT questions (not
    a general/specific pair of the same topic) ending up matched to the same
    rubric because one's keywords are a loose substring of the other's
    wording -- e.g. 'supervised learning' inside 'unsupervised learning'."""
    unrelated_pairs = [
        ("What is supervised learning, and when would you use it?", "What is unsupervised learning, and where can it be useful?"),
        ("What is clustering, and where can it be useful?", "What is the basic idea behind random forest?"),
    ]
    for q1, q2 in unrelated_pairs:
        c1, c2 = director.rubric_for(q1), director.rubric_for(q2)
        assert c1 and c2 and c1 != c2, f"{q1!r} and {q2!r} were matched to the same rubric"


def test_rubric_coverage_has_not_regressed():
    """A floor, not a ceiling -- this fails loudly if a future edit to
    RUBRICS accidentally narrows a key tuple and drops coverage."""
    questions = _all_questions()
    covered = sum(1 for q in questions if director.rubric_for(q))
    assert covered >= 25, f"Rubric coverage dropped to {covered}/{len(questions)}"


@pytest.mark.parametrize(
    "question,answer",
    [
        ("What is overfitting, and how can it be reduced?", "Overfitting is when a model memorizes the training data too closely and performs poorly on new unseen data. It can be reduced using regularization, more training data, or simplifying the model."),
        ("What do precision and recall measure?", "Precision measures how many predicted positives were actually correct, and recall measures how many actual positives were found by the model."),
        ("How would you handle missing values in a dataset?", "I would either remove the rows with missing values or impute them using the mean or median depending on the situation."),
        ("How does K-nearest neighbours make a prediction?", "KNN looks at the distance to the nearest neighbours and predicts based on the majority vote among the closest points."),
        ("What is the basic idea behind random forest?", "Random forest combines multiple decision trees and takes a vote or average of them to improve accuracy and reduce overfitting."),
        ("What is unsupervised learning, and where can it be useful?", "Unsupervised learning works with data that has no labels and tries to find patterns or groupings, like customer segmentation."),
        ("What is supervised learning, and when would you use it?", "Supervised learning uses labelled input output examples with a target, so it is used when you already have training examples with known answers."),
        ("What is cross-validation, and why is it useful?", "Cross validation splits the data into multiple folds and trains the model several times to get a more reliable estimate of performance."),
        ("Why is data preprocessing important before model training?", "Preprocessing cleans the data, handles missing values, and scales features so the model trains properly and gives accurate results."),
        ("When can accuracy be a misleading evaluation metric?", "Accuracy can be misleading with imbalanced classes, where predicting the majority class every time gives a high score but is not useful."),
    ],
)
def test_realistic_correct_answers_score_correct(monkeypatch, question, answer):
    monkeypatch.setattr(ai_service, "_client", None)
    result = ai_service.evaluate_turn(question, answer, "data_and_evaluation")
    assert result["correctness"] == "correct", f"{question!r} scored {result['correctness']!r} for a correct answer"


@pytest.mark.parametrize(
    "question,answer",
    [
        ("What is overfitting, and how can it be reduced?", "I am not sure, maybe something about the model being big."),
        ("What do precision and recall measure?", "I really enjoyed my college fest last year with my friends and it was a lot of fun for everyone who came."),
        ("What is unsupervised learning, and where can it be useful?", "Supervised learning uses labelled data with a target output for training a model on known answers."),
    ],
)
def test_wrong_or_off_topic_answers_are_not_scored_correct(monkeypatch, question, answer):
    monkeypatch.setattr(ai_service, "_client", None)
    result = ai_service.evaluate_turn(question, answer, "data_and_evaluation")
    assert result["correctness"] != "correct", f"{question!r} incorrectly scored 'correct' for a wrong/off-topic answer"


def test_topical_overlap_penalizes_long_off_topic_answers():
    question = "What is overfitting, and how can it be reduced?"
    off_topic = "I really enjoyed my college fest last year with my friends and it was a lot of fun for everyone who came to see it."
    assert director.topical_overlap(question, off_topic) == 0.0
