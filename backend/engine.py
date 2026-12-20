from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .ai_provider import get_runtime_config_summary
from .audio_services import synthesize_speech, transcribe_audio
from .exam_flow_service import (
    is_clarification_request,
    rephrase_question,
    handle_identity_phase,
    handle_part1_phase,
    handle_part2_followup_phase,
    handle_part2_long_phase,
    handle_part3_phase,
    start_session,
)
from .answer_feedback_service import build_answer_feedback
from .feedback_service import CoachingNotes, build_reply, coach_spoken_answer_detailed
from .part1_feedback_service import coach_part1_answer
from .learner_support_service import is_focused_part1, is_system_rewrite, merge_observation
from .question_bank_service import (
    get_practice_options,
    get_question_bank_summary,
)
from .report_service import build_fallback_report, build_report, build_session_learning_summary
from .answer_history import save_answer_stats
from .schemas import AnswerFeedback, ChatMessage, ExamSession


@dataclass
class ProcessedAnswer:
    session: ExamSession
    assistant_message: ChatMessage
    spoken_text: str
    start_prep_timer: bool
    feedback: AnswerFeedback
    answered_question: str
    answered_phase: str


def process_answer(
    session: ExamSession,
    answer: str,
    source: str = "text",
    duration: float | None = None,
) -> tuple[ExamSession, ChatMessage, str, bool]:
    """Backward-compatible wrapper kept for existing tests and callers."""
    result = process_answer_detailed(session, answer, source=source, duration=duration)
    return result.session, result.assistant_message, result.spoken_text, result.start_prep_timer


def process_answer_detailed(
    session: ExamSession,
    answer: str,
    source: str = "text",
    duration: float | None = None,
    *,
    on_review: Callable[[AnswerFeedback], None] | None = None,
    on_prefix: Callable[[str], bool] | None = None,
) -> ProcessedAnswer:
    phase = session.phase
    previous_question = session.current_question
    session.messages.append(ChatMessage(role="user", content=answer, phase=phase))
    if phase == "part3" and is_clarification_request(answer):
        original = session.part3_questions[-1] if session.part3_questions else previous_question
        reply = rephrase_question(original)
        session.current_question = reply
        message = ChatMessage(role="assistant", content=reply, phase=phase)
        session.messages.append(message)
        feedback = AnswerFeedback(mode="practice" if session.practice_mode else "mock", kind="clarification")
        return ProcessedAnswer(session, message, reply, False, feedback, previous_question, phase)

    save_answer_stats(session, answer, source, duration, phase)
    stats = session.answer_stats[-1]
    practice_mode = session.practice_mode

    def make_feedback(fields, notes, kind=None):
        correction, tip, natural, available = fields
        return build_answer_feedback(
            answer=answer, phase=phase, source=source, duration=duration,
            words_per_minute=stats.words_per_minute, word_count=stats.word_count,
            practice_mode=practice_mode, correction=correction, tip=tip,
            natural_version=natural, feedback_available=available, kind=kind, notes=notes,
        )

    feedback = None
    correction = None
    expression_tip = None
    upgraded_answer = None
    feedback_available = True
    adaptation_notice = False
    answer_kind = None
    notes = CoachingNotes()
    include_upgrade = (
        session.practice_mode
        and session.answer_expansion_mode
        and phase in {"part1", "part2_long", "part2_followup", "part3"}
    )
    focused_part1 = is_focused_part1(session)
    part3_step = None
    if focused_part1:
        adaptive = session.feedback_adaptation == "adaptive"
        profile = session.learner_support_profile
        result = coach_part1_answer(previous_question, answer, include_upgrade,
                                    profile if adaptive else None, is_system_rewrite(session, answer), source,
                                    on_prefix=on_prefix)
        correction, expression_tip, upgraded_answer, feedback_available = result.feedback
        answer_kind = result.kind
        notes = result.notes
        if adaptive:
            repeated = any(item.question == previous_question and item.answer.strip() == answer.strip()
                           for item in session.candidate_answers[:-1])
            merge_observation(profile, None if repeated else result.observation,
                              previous_question, answer, len(session.candidate_answers))
            adaptation_notice = feedback_available and not profile.notice_shown
            profile.notice_shown = profile.notice_shown or adaptation_notice
    elif session.practice_mode and phase != "identity":
        args = (previous_question, answer, include_upgrade, phase, source)
        if phase == "part3" and len(session.part3_history) + 1 < session.part3_target_count:
            # Only the main request thread advances the session. Coaching uses
            # immutable inputs and need not wait for a dynamic follow-up.
            def review_part3():
                fields, details = coach_spoken_answer_detailed(*args, on_prefix=on_prefix)
                review = make_feedback(fields, details)
                if on_review and review.available:
                    on_review(review)
                return fields, details, review

            with ThreadPoolExecutor(max_workers=1) as worker:
                coaching = worker.submit(review_part3)
                part3_step = handle_part3_phase(session, answer, previous_question)
                feedback_fields, notes, feedback = coaching.result()
        else:
            feedback_fields, notes = coach_spoken_answer_detailed(*args, on_prefix=on_prefix)
        correction, expression_tip, upgraded_answer, feedback_available = feedback_fields

    if phase == "identity":
        next_content, start_prep_timer = handle_identity_phase(session)

    elif phase == "part1":
        next_content, start_prep_timer = handle_part1_phase(session, answer)

    elif phase == "part2_long":
        next_content, start_prep_timer = handle_part2_long_phase(session, answer, duration)

    elif phase == "part2_followup":
        next_content, start_prep_timer = handle_part2_followup_phase(session, answer)

    elif phase == "part3":
        next_content, start_prep_timer = part3_step or handle_part3_phase(session, answer, previous_question)
    else:
        next_content = "The test is complete. Tap **Get Score**."
        start_prep_timer = False

    if session.phase == "part2_long" and next_content.startswith("Please continue"):
        session.current_question = session.cue_card["prompt"]
    elif session.phase == "part3" and session.part3_questions:
        session.current_question = session.part3_questions[-1]
    else:
        session.current_question = next_content

    reply = build_reply(correction, expression_tip, upgraded_answer, next_content,
                        feedback_available, merge_natural_version=session.practice_mode)
    assistant_message = ChatMessage(role="assistant", content=reply, phase=session.phase,
                                    adaptation_notice=adaptation_notice)
    session.messages.append(assistant_message)
    if feedback is None:
        feedback = make_feedback((correction, expression_tip, upgraded_answer, feedback_available),
                                 notes, answer_kind)
    return ProcessedAnswer(
        session=session,
        assistant_message=assistant_message,
        spoken_text=next_content,
        start_prep_timer=start_prep_timer,
        feedback=feedback,
        answered_question=previous_question,
        answered_phase=phase,
    )
