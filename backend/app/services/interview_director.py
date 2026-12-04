"""Deterministic guardrails around the LLM interview loop.
Prevents clarification from being scored, blocks malformed follow-ups, detects likely
interviewer-audio leakage, and supplies concept rubrics for common ML questions.
"""
import random
import re
from difflib import SequenceMatcher

RUBRICS = [
    (('decision tree','advantage'), ['easy to interpret','interpretable','white box','little preprocessing','no scaling','classification','regression','nonlinear','feature importance']),
    (('supervised learning',), ['labelled','labeled','input','output','target','training examples']),
    (('features','labels'), ['feature','input','label','output','target']),
    (('logistic regression',), ['classification','probability','categorical','binary','class']),
    # More specific tuples are listed before broader ones that could also
    # match the same wording (e.g. "performs well ... after deployment" also
    # contains "deploy" + "model", so it must be checked before the generic
    # deploy/model rubric or it would be graded against the wrong concepts).
    (('performs well','deployment'), ['overfitting','data drift','different distribution','monitor','retrain','real world data','feature mismatch']),
    (('deploy','model'), ['save','serialize','api','endpoint','container','cloud','monitor','version']),
    (('project','contribution'), ['problem','role','built','implemented','dataset','model','result','accuracy']),
    (('decision tree',), ['tree','node','branch','split','condition','leaf','if else','decision rule']),
    (('nearest neighbours',), ['distance','neighbor','neighbour','nearest','majority vote','majority class','closest points','k value']),
    (('house','price'), ['feature','historical data','regression','trend','area','location','size','train','predict','continuous value']),
    (('classification','regression'), ['categorical','discrete','continuous','class','numeric value','predict category','predict number']),
    (('clustering',), ['unsupervised','group','similar','no labels','pattern','segmentation','k means']),
    (('random forest',), ['multiple trees','multiple','ensemble','voting','vote','average','combine','overfitting','accuracy']),
    (('application','classification'), ['spam','fraud','medical diagnosis','image recognition','sentiment','categorize','disease detection','email filter']),
    (('machine learning','example'), ['learn from data','pattern','without explicit programming','prediction','recommendation','spam detection','image recognition','experience']),
    # Checked after the generic 'supervised learning' entry structurally, but
    # word-boundary matching (see _phrase_in) keeps the two independent: the
    # substring "supervised learning" inside "unsupervised learning" is no
    # longer treated as a match for the supervised-learning rubric.
    (('unsupervised learning',), ['no labels','clustering','grouping','pattern discovery','without target','similarity','unlabeled','unlabelled']),
    (('training','validation','test'), ['evaluate','unseen data','avoid overfitting','tune hyperparameters','generalization','fair evaluation','prevent leakage']),
    (('overfitting',), ['too complex','memorize','training data','generalize','regularization','more data','simplify model','cross validation','reduce features']),
    (('accuracy','misleading'), ['imbalanced','class imbalance','precision','recall','majority class','skewed data','f1 score']),
    (('precision','recall'), ['true positive','false positive','false negative','positive','predicted','actual','correct','found','relevant']),
    (('data preprocessing',), ['clean','missing values','scale','normalize','noise','consistent format','remove error','encode']),
    (('missing values',), ['remove','impute','mean','median','mode','drop rows','fill','predict missing','ignore']),
    (('cross validation',), ['fold','split','multiple times','several times','average','reduce overfitting','reliable','robust','estimate','generaliz']),
    (('testing','monitoring'), ['detect error','prevent failure','data drift','performance degrad','catch bug','reliab','trust','monitor']),
]

_STOPWORDS = {
    'the','is','are','a','an','of','to','in','on','for','and','or','with','what','how','why','when','which',
    'do','does','can','you','your','it','this','that','be','as','by','from','at','about','into','if','not',
    'no','then','than','so','we','they','he','she','was','were','will','would','should','could','has','have',
    'had','their','its','these','those','one','give','name','tell','me','would you','did','my',
}

NON_ANSWER_HINTS = ('what do you mean','can you explain','can you clarify','i do not understand','i dont understand','repeat','say again','could you repeat','give me a moment','can i ask','what type of technique','what type of skill')
INVALID_FOLLOWUP = ('must be simpler','short answer','answer briefly','say short','be simpler than','follow-up must')

def normalize(text:str)->str:
    return ' '.join(re.findall(r'[a-z0-9]+', (text or '').lower()))

def _phrase_in(phrase:str, text:str)->bool:
    """Substring match that still requires a real word start.

    Plain `in` containment lets 'supervised learning' match inside
    'unsupervised learning', which used to make an unsupervised-learning
    answer get graded against the supervised-learning rubric. This allows a
    trailing suffix (so 'feature' still matches 'features') but blocks a
    match that starts mid-word (so 'supervised' cannot match inside
    'unsupervised').
    """
    if not phrase:
        return False
    return re.search(r'(?<![a-z0-9])' + re.escape(phrase), text) is not None

def likely_non_answer(text:str)->bool:
    low=normalize(text)
    return any(_phrase_in(normalize(p), low) for p in NON_ANSWER_HINTS)

def leakage_similarity(candidate:str, interviewer:str)->float:
    a,b=normalize(candidate),normalize(interviewer)
    if not a or not b: return 0.0
    return SequenceMatcher(None,a,b).ratio()

def rubric_for(question:str)->list[str]:
    low=normalize(question)
    for keys, concepts in RUBRICS:
        if all(_phrase_in(normalize(k), low) for k in keys): return concepts
    return []

def _concept_present(concept:str, answer_norm:str)->bool:
    """Whether a candidate's answer conveys a rubric concept.

    Used to require the concept's exact phrase as one contiguous substring
    (`_phrase_in`). That is real evidence for a single word ("neighbor"), but
    for a multi-word concept it silently threw away correct answers just for
    using a different word order or an extra word in between -- e.g. a
    candidate saying "the closest data points" (not "closest points") for the
    KNN rubric's 'closest points', or "new data unseen one" (not "unseen
    data") for the train/test rubric's 'unseen data'. Both convey the exact
    right idea and would read as correct to a human interviewer, but scored
    as 0 concepts detected and got marked flatly "incorrect".

    For a multi-word concept this now instead requires every one of its
    significant words (stopwords aside) to appear somewhere in the answer,
    in any order and not necessarily adjacent -- still real evidence the
    concept was actually explained, just not brittle about phrasing. A
    single-word concept keeps the original substring check.
    """
    words = [w for w in concept.split() if w not in _STOPWORDS]
    if len(words) <= 1:
        return _phrase_in(concept, answer_norm)
    return all(_phrase_in(w, answer_norm) for w in words)

def concept_coverage(question:str, answer:str)->dict:
    concepts=rubric_for(question)
    if not concepts: return {'expected_concepts':[], 'detected_concepts':[], 'missing_concepts':[]}
    low=normalize(answer)
    detected=[c for c in concepts if _concept_present(normalize(c), low)]
    return {'expected_concepts':concepts,'detected_concepts':detected,'missing_concepts':[c for c in concepts if c not in detected]}

def topical_overlap(question:str, answer:str)->float:
    """Rough on-topic signal for questions with no dedicated rubric.

    Returns the fraction of the question's own meaningful keywords that show
    up (exactly or as a substring) in the candidate's answer. This exists so a
    long but completely unrelated answer is not scored as 'correct' purely for
    being lengthy.
    """
    q_tokens=[w for w in normalize(question).split() if len(w)>3 and w not in _STOPWORDS]
    if not q_tokens: return 1.0
    a_tokens=set(normalize(answer).split())
    if not a_tokens: return 0.0
    hits=0
    for w in q_tokens:
        if w in a_tokens or any((w in tok or tok in w) for tok in a_tokens if len(tok)>3):
            hits+=1
    return hits/len(q_tokens)

def validate_followup(text:str, original_question:str='')->str:
    q=' '.join((text or '').strip().split())
    low=q.lower()
    if any(bad in low for bad in INVALID_FOLLOWUP) or len(q.split())<5 or len(q.split())>30 or not q.endswith('?'):
        return fallback_followup(original_question)
    if q.count('?')!=1: return fallback_followup(original_question)
    return q

def fallback_followup(question:str)->str:
    low=normalize(question)
    if _phrase_in('unsupervised learning', low): return 'Can you give one simple example where there are no labels to learn from?'
    if _phrase_in('decision tree', low): return 'Why is interpretability useful when a Decision Tree is used in a real project?'
    if _phrase_in('supervised learning', low): return 'Can you give one simple example of a supervised learning problem?'
    if _phrase_in('features', low) and _phrase_in('labels', low): return 'In house-price prediction, which value would be the label and why?'
    if _phrase_in('logistic regression', low): return 'Why is logistic regression suitable for a classification problem?'
    if _phrase_in('deploy', low): return 'After exposing the model through an API, how would you monitor it in production?'
    return 'Can you explain one practical reason why this concept is useful?'

_REACTIONS_FULLY_CORRECT = (
    'Strong answer, you covered the key idea accurately.',
    "That's exactly right, nicely explained.",
    'Good, that covers the core idea well.',
    "Correct, and clearly put -- that's exactly what I was looking for.",
)
_REACTIONS_CORRECT_BUT_INCOMPLETE = (
    "Good, that's largely correct. I'd have also liked to hear about {concept}.",
    "That's on the right track. One thing I expected at this point was {concept}.",
    "Solid answer overall. To make it complete, I was also expecting {concept}.",
)
_REACTIONS_PARTIAL = (
    "Your answer is partially correct. I was also looking for {concept}. Please include that point to make the answer complete.",
    "You're partly there. What I expected you to also say at this point was {concept}.",
    "That covers part of it. The piece I expected here was {concept}.",
)
_REACTIONS_INCORRECT = (
    "That isn't quite technically correct yet. Let me probe the core concept with a simpler follow-up.",
    "I expected something different there -- let's revisit this with an easier follow-up.",
    "That doesn't cover the core idea I was looking for. I'll ask it a simpler way.",
)

def professional_reaction(correctness:str, missing:list[str]|None=None)->str:
    """Live spoken/written reaction to a scored answer.

    Previously a single fixed sentence per correctness tier -- the exact
    same words every single time a candidate answered correctly (or
    partially, or incorrectly), which read as robotic/canned, and a 'correct'
    answer always got an unconditional "a stronger answer could still add
    X" hedge even with nothing actually missing -- which is what candidates
    were hearing as "it says I expected more even when I answered
    correctly". Now: a real full-marks answer (nothing in `missing`) gets
    unhedged praise, an answer that cleared the bar but still has a
    specific missing point names that point instead of a generic hedge, and
    each tier picks from several phrasings so two similar answers back to
    back don't sound identical.
    """
    missing=missing or []
    if correctness=='correct':
        if not missing:
            return random.choice(_REACTIONS_FULLY_CORRECT)
        return random.choice(_REACTIONS_CORRECT_BUT_INCOMPLETE).format(concept=missing[0])
    if correctness=='partial':
        concept = missing[0] if missing else 'one more important technical point'
        return random.choice(_REACTIONS_PARTIAL).format(concept=concept)
    if correctness=='incorrect':
        return random.choice(_REACTIONS_INCORRECT)
    return 'Thank you. Let us continue.'


# Bounded interview-logistics FAQ. A candidate asking "how many rounds are
# left" or "how much time do I have" is not answering the technical question
# and is not asking for it to be repeated/clarified either -- it's a genuine
# question about the interview process itself, and a real interviewer would
# just answer it. This is deliberately a closed whitelist, not open-ended
# LLM Q&A: the answer always comes from real interview state (see
# adaptive_engine.submit_answer), never a guess, and anything not matching
# one of these categories falls straight through to the existing
# clarification/answer-evaluation path -- this must never become a general
# chatbot inside the interview.
_META_QUESTION_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ('rounds_remaining', ('how many rounds', 'how many more rounds', 'which round am i', 'what round am i', 'what round is this')),
    ('time_remaining', ('how much time', 'how long do i have', 'how much time left', 'time left', 'how long is left', 'when does this end', 'how long does this interview take')),
    ('questions_remaining', ('how many questions', 'how many more questions', 'questions are left', 'questions left in this round')),
    ('scoring_method', ('how am i being scored', 'how is this scored', 'how will i be scored', 'how am i graded', 'how is this graded', 'what are you looking for in my answer')),
    ('progress_check', ('am i doing okay', 'am i doing ok', 'am i doing well', 'how am i doing so far', 'is my performance good')),
    ('expected_answer', (
        'what could i have said', 'what should i have said', 'what should i have told', 'what could i have told',
        'what did you expect', 'what were you expecting', 'what was the expected answer', 'what was i supposed to say',
        'what did you want me to say', 'what was i supposed to answer', 'what should the answer have been',
        'what was missing in my answer', 'what did i miss',
    )),
]

def meta_question_intent(text:str)->str|None:
    """Classify a bounded set of interview-logistics questions.

    Returns a category key from _META_QUESTION_PATTERNS, or None if the
    utterance doesn't match one -- in which case it is not a meta-question at
    all and the normal clarification/answer pipeline handles it as before.
    """
    low=normalize(text)
    if not low:
        return None
    for category, phrases in _META_QUESTION_PATTERNS:
        for phrase in phrases:
            if _phrase_in(normalize(phrase), low):
                return category
    return None


# Fixed phrase bank for live backchannel cues (see frontend/lib/conversationalCues.ts
# for when these fire). These are spoken into a natural pause while the
# candidate is still answering, not after -- a short "good, keep going" or a
# gentle "let's stay on topic", never a scored judgement. Kept as a small,
# closed set (not LLM-generated) for two reasons: latency (there is no time
# budget for a Gemini round trip mid-sentence) and predictability (a cue that
# talks over the candidate must never itself say something clumsy or
# off-tone). Multiple variants per kind exist purely so repeated cues across
# a long interview don't feel robotic; the endpoint returns all variants and
# the frontend picks one at random per firing.
BACKCHANNEL_PHRASES: dict[str, tuple[str, ...]] = {
    # The "good, keep going" backchannel was removed by request -- it read as
    # a hollow, repeated compliment. "refocus" and "encourage" stay: they
    # carry real information (drifting off-topic, visible nervousness), not
    # a generic pat on the back.
    "refocus": (
        "Wait, I think that is drifting out of this topic, try to bring it back.",
        "Hold on, that does not quite belong to this topic, let's stay focused.",
        "That is a bit off track for this question, please steer back to it.",
    ),
    "encourage": (
        "Take your time, don't get nervous.",
        "You are doing fine, no need to rush.",
        "It's okay, relax a little and continue at your own pace.",
        "No pressure, just explain it your way.",
    ),
}

# The two integrity-threshold alerts (see the integrityScore effect in
# frontend/app/interview/page.tsx) used to speak through the browser's own
# speechSynthesis instead of a pre-synthesized file, because they needed to
# fire instantly the moment a threshold is crossed with no time to wait on a
# network round trip. That meant they came out in the browser's default
# system voice -- audibly a completely different voice from the interviewer
# (Piper) mid-interview, which read as a glitch. Exactly one fixed phrase
# per threshold (never randomized, unlike BACKCHANNEL_PHRASES above) so the
# wording is a single source of truth for both the spoken line and the
# on-screen banner text; pre-synthesized at interview start alongside the
# cue phrases (see /api/interview/cue-phrases) so playing one at the actual
# threshold-crossing moment is just picking up an already-cached file, same
# as every other line the interviewer speaks -- one voice, always.
INTEGRITY_ALERT_PHRASES: dict[str, tuple[str, ...]] = {
    "below_50": (
        "Warning. Your integrity score is below 50. Please make sure you are visible on camera.",
    ),
    "below_40": (
        "Warning. Your integrity score has dropped below 40. This interview will now be ended automatically for recruiter review.",
    ),
}
