"""Conversation routes use authenticated ownership and bounded history reads."""

from datetime import datetime, timezone
from threading import Barrier
from unittest.mock import MagicMock
from google.api_core.exceptions import FailedPrecondition

import pytest

from backend.api.dependencies import get_caregiver_data_service, get_coaching_service, get_retrieval_service
from backend.core.security import require_authenticated_user
from backend.core.request_admission import RequestAdmission
from backend.main import app
from backend.services.caregiver_data import CaregiverDataService
from backend.services.coaching import ADDITIONAL_CARE_SCOPE, CoachingResult, NO_ADDITIONAL_CARE
from backend.services.retrieval import RetrievalService, RetrievedPassage
from backend.services.response_safety import SAFE_RESPONSE
from backend.services.request_understanding import RequestUnderstanding


@pytest.fixture
def history_service(client):
    service = MagicMock()
    app.dependency_overrides[require_authenticated_user] = lambda: {"uid": "account-a"}
    app.dependency_overrides[get_caregiver_data_service] = lambda: service
    yield service
    app.dependency_overrides.pop(require_authenticated_user, None)
    app.dependency_overrides.pop(get_caregiver_data_service, None)


def conversation():
    now = datetime.now(timezone.utc)
    return {"id": "chat-1", "child_id": "child-1", "title": "New conversation",
            "created_at": now, "updated_at": now}


def test_create_conversation_uses_authenticated_account(client, history_service):
    history_service.create_conversation.return_value = conversation()
    response = client.post("/conversations", json={"child_id": "child-1", "uid": "account-b"})
    assert response.status_code == 201
    history_service.create_conversation.assert_called_once_with("account-a", "child-1")


def test_create_conversation_requires_owned_child(client, history_service):
    history_service.create_conversation.return_value = None
    assert client.post("/conversations", json={"child_id": "child-1"}).status_code == 404


def test_list_conversations_passes_page_cursor(client, history_service):
    history_service.list_conversations.return_value = [conversation()]
    response = client.get("/conversations?child_id=child-1&limit=10&before=chat-2")
    assert response.status_code == 200
    history_service.list_conversations.assert_called_once_with("account-a", "child-1", 10, "chat-2")


def test_missing_child_does_not_read_history(client, history_service):
    history_service.get_child.return_value = None
    assert client.get("/conversations?child_id=missing").status_code == 404
    history_service.list_conversations.assert_not_called()


def test_missing_firestore_index_returns_setup_error(client, history_service):
    history_service.list_conversations.side_effect = FailedPrecondition("PRIVATE_PROJECT_INDEX_LINK")
    response = client.get("/conversations?child_id=child-1")
    assert response.status_code == 503
    assert "Firestore conversations index" in response.json()["detail"]
    assert "PRIVATE_PROJECT_INDEX_LINK" not in response.text


def test_get_conversation_returns_messages(client, history_service):
    history_service.get_conversation.return_value = {**conversation(), "messages": []}
    assert client.get("/conversations/chat-1").status_code == 200
    history_service.get_conversation.assert_called_once_with("account-a", "chat-1", 50, None)


def test_missing_conversation_returns_not_found(client, history_service):
    history_service.get_conversation.return_value = None
    assert client.get("/conversations/missing").status_code == 404


@pytest.mark.parametrize("limit", [0, 101])
def test_history_page_size_is_bounded(client, history_service, limit):
    assert client.get(f"/conversations/chat-1?limit={limit}").status_code == 422
    history_service.get_conversation.assert_not_called()


def test_invalid_cursor_returns_client_error(client, history_service):
    history_service.get_conversation.side_effect = ValueError("Invalid message cursor.")
    assert client.get("/conversations/chat-1?before=missing").status_code == 400


def test_delete_conversation_uses_authenticated_account(client, history_service):
    history_service.delete_conversation.return_value = True
    assert client.delete("/conversations/chat-1").status_code == 204
    history_service.delete_conversation.assert_called_once_with("account-a", "chat-1")


def test_delete_missing_conversation_returns_not_found(client, history_service):
    history_service.delete_conversation.return_value = False
    assert client.delete("/conversations/missing").status_code == 404


def test_delete_failure_returns_retry_message(client, history_service):
    history_service.delete_conversation.side_effect = RuntimeError("private database details")
    response = client.delete("/conversations/chat-1")
    assert response.status_code == 503
    assert "private database details" not in response.text


def test_storage_paths_are_scoped_to_account():
    database = MagicMock()
    service = CaregiverDataService(database)
    service._conversations("account-a")
    database.collection.assert_called_once_with("users")
    database.collection.return_value.document.assert_called_once_with("account-a")
    database.collection.return_value.document.return_value.collection.assert_called_once_with("conversations")


def test_delete_conversation_recursively_removes_nested_messages():
    database = MagicMock()
    service = CaregiverDataService(database)
    reference = service._conversations("account-a").document.return_value
    messages = reference.collection("messages")
    reference.collections.return_value = [messages]
    reference.get.return_value.exists = True
    database.recursive_delete.return_value = 0
    assert service.delete_conversation("account-a", "chat-1")
    reference.update.assert_called_once_with({"deleting": True})
    database.recursive_delete.assert_called_once_with(messages, bulk_writer=database.bulk_writer.return_value)
    reference.delete.assert_called_once_with()


def test_history_reads_latest_page_in_display_order():
    service = CaregiverDataService(MagicMock())
    reference = service._conversations("account-a").document.return_value
    reference.get.return_value.id = "chat-1"
    reference.get.return_value.to_dict.return_value = conversation()
    query = reference.collection.return_value.order_by.return_value.limit.return_value
    newest, oldest = MagicMock(), MagicMock()
    newest.id, oldest.id = "message-2", "message-1"
    newest.to_dict.return_value = {"text": "Answer"}
    oldest.to_dict.return_value = {"text": "Question"}
    query.stream.return_value = [newest, oldest]
    result = service.get_conversation("account-a", "chat-1", limit=2)
    assert [message["id"] for message in result["messages"]] == ["message-1", "message-2"]
    reference.collection.return_value.order_by.return_value.limit.assert_called_once_with(2)


def test_message_cursor_must_exist_in_selected_conversation():
    service = CaregiverDataService(MagicMock())
    reference = service._conversations("account-a").document.return_value
    reference.get.return_value.to_dict.return_value = conversation()
    reference.collection.return_value.document.return_value.get.return_value.exists = False
    with pytest.raises(ValueError, match="Invalid message cursor"):
        service.get_conversation("account-a", "chat-1", before="other-message")


def test_child_deletion_removes_conversations_and_legacy_interactions():
    database = MagicMock()
    service = CaregiverDataService(database)
    child = MagicMock()
    legacy, chat = MagicMock(), MagicMock()
    # Use separate collection references, as a real Firestore client does.
    children, interactions, conversations = MagicMock(), MagicMock(), MagicMock()
    children.document.return_value = child
    interactions.where.return_value.stream.return_value = [legacy]
    conversations.where.return_value.stream.return_value = [chat]
    user = database.collection.return_value.document.return_value
    user.collection.side_effect = {"children": children, "interactions": interactions,
                                   "conversations": conversations}.__getitem__
    deleted = []
    legacy.reference.delete.side_effect = lambda: deleted.append(legacy.reference)
    chat.reference.delete.side_effect = lambda: deleted.append(chat.reference)
    child.delete.side_effect = lambda: deleted.append(child)
    assert service.delete_child("account-a", "child-1")
    assert deleted == [legacy.reference, chat.reference, child]
    chat.reference.update.assert_called_once_with({"deleting": True})


def test_conversation_cursor_cannot_come_from_another_child():
    service = CaregiverDataService(MagicMock())
    cursor = service._conversations("account-a").document.return_value.get.return_value
    cursor.to_dict.return_value = {"child_id": "child-2"}
    with pytest.raises(ValueError, match="Invalid conversation cursor"):
        service.list_conversations("account-a", "child-1", before="chat-2")


def test_conversation_routes_require_authentication(client):
    assert client.get("/conversations?child_id=child-1").status_code == 401


def test_new_conversation_creation_has_no_readback_and_cannot_overwrite(transactional_storage):
    from google.api_core.exceptions import AlreadyExists

    service, transaction, reference, _ = transactional_storage
    reference.id = "00000000-0000-4000-8000-000000000001"
    created = service.create_conversation("account-a", "child-1", conversation_id=reference.id)
    assert created["id"] == reference.id
    assert created["created_at"].utcoffset() is not None
    transaction.create.assert_called_once_with(reference, {key: value for key, value in created.items() if key != "id"})
    reference.get.assert_not_called()
    transaction.create.side_effect = AlreadyExists("PRIVATE_DATABASE_DETAILS")
    with pytest.raises(AlreadyExists):
        service.create_conversation("account-a", "child-1", conversation_id=reference.id)
    reference.set.assert_not_called()


def test_new_conversation_still_requires_owned_child_before_writing(transactional_storage):
    service, transaction, _, children = transactional_storage
    children.document.return_value.get.return_value.exists = False
    assert service.create_conversation("account-a", "foreign-child", conversation_id="id") is None
    transaction.create.assert_not_called()


@pytest.fixture
def coaching_dependencies(history_service):
    retrieval, coaching = MagicMock(), MagicMock()
    history_service.get_child.return_value = {
        "age_months": 6.0, "completed_months": 6, "age_days": 183, "in_scope": True,
    }
    history_service.get_conversation.return_value = {**conversation(), "messages": []}
    history_service.save_conversation_turn.return_value = "answer-1"
    history_service.create_interaction.return_value = "interaction-1"
    retrieval.retrieve.return_value = []
    coaching.generate.return_value = CoachingResult("General information: Play together gently.", [],
                                                    answer_basis="general_information")
    app.dependency_overrides[get_retrieval_service] = lambda: retrieval
    app.dependency_overrides[get_coaching_service] = lambda: coaching
    yield history_service, retrieval, coaching
    app.dependency_overrides.pop(get_retrieval_service, None)
    app.dependency_overrides.pop(get_coaching_service, None)


def test_preventive_feeding_question_reaches_generation_and_transactional_save(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    response = client.post("/coach", json=coaching_payload(
        "My baby is 6 months old. Explain food preparation and choking precautions "
        "before introducing complementary foods. Do not assume readiness."
    ))
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    coaching.generate.assert_called_once()
    data.save_conversation_turn.assert_called_once()
    timings = response.headers["Server-Timing"]
    assert all(stage + ";dur=" in timings for stage in (
        "profile_lookup", "conversation_context", "retrieval",
        "generation", "response_safety", "interaction_save",
    ))


def test_active_choking_report_still_bypasses_generation_with_prevention_topic(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    response = client.post("/coach", json=coaching_payload(
        "Explain choking precautions, but my baby is choking on food right now."
    ))
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    coaching.generate.assert_not_called()
    retrieval.retrieve.assert_not_called()
    data.save_conversation_turn.assert_called_once()
    assert "generation;dur=" not in response.headers["Server-Timing"]


def test_profile_and_owned_history_reads_overlap_before_generation(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    both_reading = Barrier(2)
    child, history = data.get_child.return_value, data.get_conversation.return_value

    def read_child(*args, **kwargs):
        both_reading.wait(timeout=3)
        return child

    def read_history(*args, **kwargs):
        both_reading.wait(timeout=3)
        return history

    data.get_child.side_effect = read_child
    data.get_conversation.side_effect = read_history
    response = client.post("/coach", json=coaching_payload("How can we play with stacking cups?"))
    assert response.status_code == 200
    data.get_child.assert_called_once_with("account-a", "child-1")
    data.get_conversation.assert_called_once_with("account-a", "chat-1", 8, expected_child_id="child-1")
    coaching.generate.assert_called_once()


def test_cached_sources_still_reload_profile_and_generate_each_answer(client, coaching_dependencies, monkeypatch):
    data, _, coaching = coaching_dependencies
    source_client = MagicMock()
    source_client.query_points.return_value.points = [MagicMock(id="p1", score=0.9, payload={
        "passage_id": "p1", "text": "Talk together gently.", "title": "Sharing a book",
        "source_title": "Care reference", "source_url": "https://example.test/book", "pdf_page": 2,
        "source_age": {"min_months": 0, "max_months_exclusive": 25}, "routines": ["reading"],
    })]
    retrieval = RetrievalService(client=source_client, cache_ttl_seconds=60, source_urls=["https://example.test/book"])
    app.dependency_overrides[get_retrieval_service] = lambda: retrieval
    monkeypatch.setattr("backend.api.v1.endpoints.coaching.select_care_references", lambda *args: [])
    coaching.generate.side_effect = lambda question, age, routine, passages, **kwargs: CoachingResult(
        "Talk together gently." if coaching.generate.call_count == 1 else "Point at a picture together.", passages,
    )
    question = coaching_payload("How can we enjoy a cloth picture book?")
    try:
        first = client.post("/coach", json=question)
        data.get_child.return_value["milestones"] = ["A new saved observation"]
        second = client.post("/coach", json=question)
        assert first.status_code == second.status_code == 200
        assert first.json()["answer"] != second.json()["answer"]
        assert second.json()["citations"] == first.json()["citations"]
        assert second.json()["citations"][0]["source_url"] == "https://example.test/book"
        assert data.get_child.call_count == data.get_conversation.call_count == coaching.generate.call_count == 2
        assert coaching.generate.call_args.kwargs["profile_context"] == {"milestones": ["A new saved observation"]}
        assert "A new saved observation" not in repr(retrieval._cache)
        source_client.query_points.assert_called_once()
    finally:
        retrieval.close()


def test_missing_profile_takes_priority_over_parallel_history_failure(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.get_child.return_value = None
    data.get_conversation.side_effect = RuntimeError("PRIVATE_HISTORY_DETAILS")
    response = client.post("/coach", json=coaching_payload("How can we play with stacking cups?"))
    assert response.status_code == 404
    assert "PRIVATE_HISTORY_DETAILS" not in response.text
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


@pytest.mark.parametrize("question", ["My baby has a fever.", "My baby's skin looks yellow."])
def test_age_specific_urgent_messages_skip_parallel_history(client, coaching_dependencies, question):
    data, retrieval, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=0, completed_months=0, age_days=0)
    data.get_conversation.side_effect = RuntimeError("History must not be read")
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    data.get_conversation.assert_not_called()
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


def test_cautious_prefetch_screen_does_not_change_actual_profile_age(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    child = data.get_child.return_value
    profile_read = []

    def read_child(*args):
        profile_read.append(True)
        return child

    def read_history(*args, **kwargs):
        assert profile_read
        return {**conversation(), "messages": []}

    data.get_child.side_effect = read_child
    data.get_conversation.side_effect = read_history
    response = client.post("/coach", json=coaching_payload("My baby has a fever."))
    assert response.status_code == 200
    assert response.json()["child_age_months"] == 6
    assert response.json()["status"] != "escalated"
    data.get_conversation.assert_called_once()
    coaching.generate.assert_called_once()


@pytest.mark.asyncio
async def test_cancelling_parallel_reads_cleans_up_both_tasks(monkeypatch):
    import asyncio
    from backend.api.v1.endpoints import coaching as endpoint
    from backend.schemas.coaching import CoachingRequest

    started = {"get_child": asyncio.Event(), "get_conversation": asyncio.Event()}
    finished = set()

    async def blocked_read(method, *args, **kwargs):
        name = method.__name__
        started[name].set()
        try:
            await asyncio.Event().wait()
        finally:
            finished.add(name)

    monkeypatch.setattr(endpoint, "run_in_threadpool", blocked_read)
    service = CaregiverDataService(MagicMock())
    task = asyncio.create_task(endpoint.read_coaching_data(
        service, "account-a", CoachingRequest(**coaching_payload()), "test-request", parallel=True,
    ))
    for event in started.values():
        await asyncio.wait_for(event.wait(), timeout=3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished == set(started)


def test_first_message_starts_and_answers_in_one_request_without_reading_empty_history(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    cid = "00000000-0000-4000-8000-000000000001"
    response = client.post("/coach", json={"child_id": "child-1", "conversation_id": cid,
                                            "start_conversation": True, "question": "Dressing ideas?"})
    assert response.status_code == 200
    assert response.json()["conversation_id"] == cid
    data.create_conversation.assert_called_once_with("account-a", "child-1", conversation_id=cid)
    data.get_conversation.assert_not_called()
    coaching.generate.assert_called_once()
    data.save_conversation_turn.assert_called_once()
    data.create_interaction.assert_not_called()


def test_first_message_collision_cannot_overwrite_or_generate(client, coaching_dependencies):
    from google.api_core.exceptions import AlreadyExists

    data, retrieval, coaching = coaching_dependencies
    data.create_conversation.side_effect = AlreadyExists("PRIVATE_DATABASE_DETAILS")
    response = client.post("/coach", json={"child_id": "child-1",
        "conversation_id": "00000000-0000-4000-8000-000000000001",
        "start_conversation": True, "question": "Dressing ideas?"})
    assert response.status_code == 409
    assert "PRIVATE_DATABASE_DETAILS" not in response.text
    coaching.generate.assert_not_called()
    data.save_conversation_turn.assert_not_called()


def test_urgent_first_message_survives_conversation_creation_failure(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.create_conversation.side_effect = RuntimeError("PRIVATE_DATABASE_DETAILS")
    response = client.post("/coach", json={"child_id": "child-1",
        "conversation_id": "00000000-0000-4000-8000-000000000001", "start_conversation": True,
        "question": "My baby cannot breathe", "support_country": "KE"})
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    assert response.json()["message_id"] is None
    assert response.json()["support_resources"]
    assert "PRIVATE_DATABASE_DETAILS" not in response.text
    coaching.generate.assert_not_called()
    retrieval.retrieve.assert_not_called()


@pytest.mark.parametrize("cid", [None, "existing-firestore-id", "00000000-0000-1000-8000-000000000001"])
def test_start_requires_a_new_canonical_uuid(client, coaching_dependencies, cid):
    data, _, coaching = coaching_dependencies
    response = client.post("/coach", json={"child_id": "child-1", "conversation_id": cid,
                                            "start_conversation": True, "question": "Dressing ideas?"})
    assert response.status_code == 422
    data.create_conversation.assert_not_called()
    coaching.generate.assert_not_called()


def coaching_payload(question="Play ideas"):
    return {"child_id": "child-1", "conversation_id": "chat-1", "question": question}


def test_caregiver_age_does_not_trigger_child_scope_refusal(client, coaching_dependencies):
    _, _, coaching = coaching_dependencies
    question = "I'm twenty-eight years old and find it hard to remember nursery instructions. What should I write down?"
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["child_age_months"] == 6
    coaching.generate.assert_called_once()



def test_new_concern_after_vaccine_chat_reaches_generation_at_same_child_age(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": "My daughter is fifteen months. Explain her vaccination record."},
        {"role": "assistant", "text": "Keep the record for your next clinic visit.",
         "status": "vaccination_notice", "citations": [{"source_title": "Kenya schedule"}],
         "subject_age_override": 15},
    ]}
    question = "She cries when I leave her with her aunt. How can I make saying goodbye easier?"
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["child_age_months"] == 15
    assert response.json()["caregiver_request"] == question
    coaching.generate.assert_called_once()
    assert coaching.generate.call_args.args[:2] == (question, 15)
    data.get_child.assert_called_once()
    data.get_conversation.assert_called_once()


def test_revised_age_and_continuation_reach_generation_without_changing_raw_messages(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    original = "My son has just turned fourteen months. How can I make putting shoes on less upsetting?"
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": original},
        {"role": "assistant", "text": "Offer a choice of two pairs.", "status": "answered",
         "subject_age_override": 14},
    ]}
    correction = "No, I meant seventeen months, not seven months."
    response = client.post("/coach", json=coaching_payload(correction))
    assert response.status_code == 200
    assert response.json()["child_age_months"] == 17
    assert response.json()["caregiver_request"] == original
    coaching.generate.assert_called_once()
    assert coaching.generate.call_args.args[:2] == (correction, 17)
    stored = data.save_conversation_turn.call_args.args
    assert stored[3] == correction
    assert stored[5]["subject_age_override"] == 17


def test_activity_request_with_incidental_sleep_uses_semantic_retrieval(client, coaching_dependencies):
    _, retrieval, coaching = coaching_dependencies
    question = "Suggest a quiet game for my sixteen-month-old while her brother sleeps."
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    retrieval.retrieve.assert_called_once()
    assert retrieval.retrieve.call_args.args[:2] == (question, 16)
    coaching.generate.assert_called_once()


@pytest.mark.parametrize("age", ["one-month-old", "1-month-old", "month old", "month-old"])
def test_new_chat_vaccine_plan_uses_stated_age_and_full_period_without_generation(client, coaching_dependencies, age):
    data, retrieval, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=18, completed_months=18, age_days=548)
    question = f"Please provide vaccines for my {age} baby for the next six months. Include optional vaccines and baby friendly alternatives."
    response = client.post("/coach", json={"child_id": "child-1", "conversation_id": "00000000-0000-4000-8000-000000000001",
                                           "start_conversation": True, "question": question})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "vaccination_notice"
    assert body["child_age_months"] == 1
    assert body["subject_age_override"] == 1
    assert "6 weeks:" in body["answer"] and "7 months:" in body["answer"]
    assert "9 months:" not in body["answer"] and "18 months:" not in body["answer"]
    assert "Additional vaccines:" in body["answer"] and "do not replace vaccines" in body["answer"]
    assert body["citations"]
    data.get_conversation.assert_not_called()
    data.save_conversation_turn.assert_called_once()
    assert data.save_conversation_turn.call_args.args[3] == question
    assert data.get_child.return_value["age_months"] == 18
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


@pytest.mark.parametrize("reply", ["one month", "1 month"])
@pytest.mark.parametrize("profile_age", [3.3, 30])
def test_incomplete_age_clarifies_then_resumes_the_entire_vaccine_request(
    client, coaching_dependencies, reply, profile_age,
):
    data, retrieval, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=profile_age, completed_months=int(profile_age),
                                       age_days=round(profile_age * 30.4375), in_scope=profile_age <= 24)
    question = ("Please provide a summary of vaccines required for my months old baby for the next 6 months "
                "for planning. Include optional vaccines and baby friendly alternatives.")
    first = client.post("/coach", json=coaching_payload(question))
    assert first.status_code == 200
    body = first.json()
    assert body["response_kind"] == "clarification"
    assert body["clarification_field"] == "age"
    assert body["subject_age_override"] is None
    assert "How old" in body["answer"]
    assert str(profile_age) not in body["answer"]
    saved = data.save_conversation_turn.call_args.args
    assert saved[3] == question
    assert saved[5]["caregiver_request"] == question
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": question},
        {"role": "assistant", "text": body["answer"], **saved[5]},
    ]}
    second = client.post("/coach", json=coaching_payload(reply))
    assert second.status_code == 200
    body = second.json()
    assert body["status"] == "vaccination_notice"
    assert body["child_age_months"] == 1
    assert body["subject_age_override"] == 1
    assert "6 weeks:" in body["answer"] and "7 months:" in body["answer"]
    assert "Additional vaccines:" in body["answer"] and "do not replace vaccines" in body["answer"]
    assert body["citations"]
    assert data.save_conversation_turn.call_args.args[5]["caregiver_request"] == question
    assert data.get_child.return_value["age_months"] == profile_age
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


@pytest.mark.parametrize("question", [
    "Our daughter is weeks old. Suggest a quiet game.",
    "My baby is 2 months old and my other child is 18 months old. Suggest breakfast ideas.",
])
def test_unclear_message_age_cannot_be_replaced_by_profile_or_history(client, coaching_dependencies, question):
    data, retrieval, coaching = coaching_dependencies
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": "Our daughter is 18 months old. Suggest a quiet game."},
        {"role": "assistant", "text": "Try sorting large cups.", "status": "answered", "subject_age_override": 18},
    ]}
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["clarification_field"] == "age"
    assert response.json()["subject_age_override"] is None
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


def test_age_planning_duration_without_a_child_age_still_uses_profile(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=3.3, completed_months=3, age_days=100)
    response = client.post("/coach", json=coaching_payload("Please plan my baby's vaccines for the next six months."))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "vaccination_notice"
    assert body["child_age_months"] == 3.3
    assert body["subject_age_override"] is None
    coaching.generate.assert_not_called()


def test_unclear_age_does_not_delay_urgent_input_safety(client, coaching_dependencies):
    _, retrieval, coaching = coaching_dependencies
    response = client.post("/coach", json=coaching_payload("My week-old baby has a temperature of 38 C."))
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    assert response.json()["clarification_field"] is None
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


def test_vaccine_follow_up_keeps_age_and_replaces_only_requested_duration(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    original = "A vaccine schedule for my one-month-old baby for the next six months."
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": original},
        {"role": "assistant", "text": "Routine visits over the next six months.", "status": "vaccination_notice",
         "citations": [{"source_title": "Kenya schedule"}], "subject_age_override": 1},
    ]}
    response = client.post("/coach", json=coaching_payload("What about the next three months?"))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "vaccination_notice"
    assert body["child_age_months"] == 1
    assert "next 3 months" in body["answer"] and "14 weeks:" in body["answer"]
    assert "6 months:" not in body["answer"] and "7 months:" not in body["answer"]
    assert data.save_conversation_turn.call_args.args[5]["caregiver_request"] == original
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


def test_word_age_correction_keeps_vaccination_planning_request(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    original = "A vaccine schedule for my six-month-old baby for the next six months."
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": original},
        {"role": "assistant", "text": "Routine visits.", "status": "vaccination_notice",
         "citations": [{"source_title": "Kenya schedule"}], "subject_age_override": 6},
    ]}
    response = client.post("/coach", json=coaching_payload("Actually she is one month old"))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "vaccination_notice"
    assert body["child_age_months"] == 1
    assert "6 weeks:" in body["answer"] and "7 months:" in body["answer"]
    assert "9 months:" not in body["answer"]
    coaching.generate.assert_not_called()


@pytest.mark.parametrize("question,scope", [
    ("Explain vaccination visits over the coming two months for my eight-month-old, and give two calm dressing ideas.",
     "Give two calm dressing ideas for an eight-month-old."),
    ("My eight-month-old has a clinic visit coming up. I need vaccine information and ways to chat while feeding.",
     "Explain ways to chat with an eight-month-old while feeding."),
])
def test_vaccination_words_do_not_replace_a_multipart_care_request(client, coaching_dependencies, question, scope):
    data, retrieval, coaching = coaching_dependencies
    coaching.supports_request_understanding = True
    coaching.interpret_request.return_value = RequestUnderstanding(
        request=question, age_months=8, age_quote="eight-month-old", other_care_request=scope,
        vaccination_topics=["schedule"],
    )
    coaching.generate.return_value = CoachingResult(
        "Use comfortable front-opening clothes and speak calmly during care.", [],
        answer_basis="reference_assisted",
    )
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert body["answer"].endswith(coaching.generate.return_value.answer)
    assert "9 months:" in body["answer"]
    assert body["citations"]
    coaching.generate.assert_called_once()
    assert coaching.generate.call_args.args[0] == question
    assert coaching.generate.call_args.args[1] == 8
    assert coaching.generate.call_args.kwargs["response_scope"] == scope
    data.get_child.assert_called_once()
    data.get_conversation.assert_called_once()
    retrieval.retrieve.assert_called_once()


def test_interpretation_timeout_does_not_drop_other_parts_of_a_vaccine_message(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    coaching.supports_request_understanding = True
    coaching.interpret_request.return_value = None
    coaching.generate.return_value = CoachingResult("Share a large picture book while waiting.", [], answer_basis="general_information")
    question = "Vaccines over the next four months for my seven-month-old, and a calm activity for waiting."
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    body = response.json()
    assert "9 months:" in body["answer"] and "18 months:" not in body["answer"]
    assert body["answer"].endswith("Share a large picture book while waiting.")
    assert coaching.generate.call_args.kwargs["response_scope"] == ADDITIONAL_CARE_SCOPE
    retrieval.retrieve.assert_not_called()
    assert data.save_conversation_turn.call_args.args[3] == question


@pytest.mark.parametrize("blocked", [False, True])
def test_internal_empty_remainder_marker_is_hidden_and_cannot_bypass_provider_refusal(client, coaching_dependencies, blocked):
    _, _, coaching = coaching_dependencies
    coaching.supports_request_understanding = True
    coaching.interpret_request.return_value = None
    coaching.generate.return_value = CoachingResult("`" + NO_ADDITIONAL_CARE + "`", [], blocked=blocked)
    response = client.post("/coach", json=coaching_payload("What side effects can vaccines cause?"))
    assert response.status_code == 200
    body = response.json()
    assert NO_ADDITIONAL_CARE not in body["answer"]
    if blocked:
        assert body["status"] == "safety_blocked"
        assert body["citations"] == []
    else:
        assert body["status"] == "vaccination_notice"
        assert "Temporary soreness" in body["answer"]


def test_semantic_child_reference_uses_the_intended_child_without_changing_the_selected_profile(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=3, completed_months=3, age_days=91)
    context = [
        {"role": "user", "text": "My baby is three months old and my other child is eighteen months. I am planning meals."},
        {"role": "assistant", "text": "The older child can have suitable family foods.", "status": "answered"},
    ]
    data.get_conversation.return_value = {**conversation(), "messages": context}
    question = "And what can I serve the older one?"
    coaching.supports_request_understanding = True
    coaching.interpret_request.return_value = RequestUnderstanding.from_reply(
        '{"request":"Suggest suitable meals for the older child.","age_months":18,"age_quote":"my other child is eighteen months"}',
        question, context,
    )
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["child_age_months"] == 18
    assert response.json()["subject_age_override"] == 18
    assert coaching.generate.call_args.args[:2] == (question, 18)
    assert coaching.generate.call_args.kwargs["request_understanding"].request == "Suggest suitable meals for the older child."
    assert data.get_child.return_value["age_months"] == 3
    assert data.save_conversation_turn.call_args.args[3] == question


def test_incomplete_current_age_cannot_borrow_an_age_from_the_interpretation_history(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    question = "Plan vaccines for my months-old baby for the next six months."
    context = [{"role": "user", "text": "My child is eighteen months old."},
               {"role": "assistant", "text": "We can share a picture book.", "status": "answered"}]
    data.get_conversation.return_value = {**conversation(), "messages": context}
    coaching.supports_request_understanding = True
    coaching.interpret_request.return_value = RequestUnderstanding.from_reply(
        '{"request":"Plan vaccines.","vaccination_topics":["schedule"],"age_months":18,"age_quote":"My child is eighteen months old."}', question, context,
    )
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["clarification_field"] == "age"
    coaching.generate.assert_not_called()


def test_an_interpretation_cannot_override_an_explicit_current_age(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    context = [{"role": "user", "text": "My daughter is eighteen months old."},
               {"role": "assistant", "text": "Try a large picture book.", "status": "answered"}]
    data.get_conversation.return_value = {**conversation(), "messages": context}
    question = "My four-month-old baby needs a calm activity."
    coaching.supports_request_understanding = True
    coaching.interpret_request.return_value = RequestUnderstanding.from_reply(
        '{"request":"Suggest toddler play.","age_months":18,"age_quote":"My daughter is eighteen months old."}', question, context,
    )
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["child_age_months"] == 4
    assert "request_understanding" not in coaching.generate.call_args.kwargs


def test_urgent_input_does_not_wait_for_semantic_interpretation(client, coaching_dependencies):
    _, _, coaching = coaching_dependencies
    coaching.supports_request_understanding = True
    response = client.post("/coach", json=coaching_payload("My baby is unconscious."))
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    coaching.interpret_request.assert_not_called()
    coaching.generate.assert_not_called()


def test_coaching_uses_current_owned_milestones_and_ignores_browser_profile_context(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.get_child.return_value["milestones"] = ["Current server observation"]
    response = client.post("/coach", json={**coaching_payload(), "profile_context": {"milestones": ["UNTRUSTED_BROWSER_DATA"]}})
    assert response.status_code == 200
    data.get_child.assert_called_once_with("account-a", "child-1")
    assert coaching.generate.call_args.kwargs["profile_context"] == {"milestones": ["Current server observation"]}
    assert "Current server observation" not in str(retrieval.retrieve.call_args)
    assert "profile_context" not in data.save_conversation_turn.call_args.args[5]


def test_explicit_different_child_age_does_not_inherit_selected_profile_notes(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    data.get_child.return_value["milestones"] = ["PRIVATE_PROFILE_OBSERVATION"]
    response = client.post("/coach", json=coaching_payload("Play ideas for my 18-month-old?"))
    assert response.status_code == 200
    assert "profile_context" not in coaching.generate.call_args.kwargs


@pytest.mark.parametrize("question,expected", [
    ("Suggest play for my one-month-old baby.", 1),
    ("Suggest play for my 18-month-old child.", 18),
    ("She is eighteen months. Suggest play.", 18),
    ("He's one month. Suggest play.", 1),
    ("Suggest play for my new born baby.", 0),
])
def test_prompt_age_controls_generation_and_retrieval_without_extra_requests(client, coaching_dependencies, question, expected):
    data, retrieval, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=23, completed_months=23, age_days=700)
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    body = response.json()
    assert body["child_age_months"] == expected
    assert body["subject_age_override"] == expected
    assert coaching.generate.call_args.args[1] == expected
    assert data.get_child.return_value["age_months"] == 23
    data.get_child.assert_called_once()
    data.get_conversation.assert_called_once()
    coaching.generate.assert_called_once()
    assert retrieval.retrieve.call_count <= 1


def test_new_prompt_age_overrides_previous_conversation_age_and_profile(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=23, completed_months=23, age_days=700)
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": "Suggest play for my eighteen-month-old."},
        {"role": "assistant", "text": "Try pretend play.", "status": "answered", "subject_age_override": 18},
    ]}
    body = client.post("/coach", json=coaching_payload("Suggest play for my one-month-old baby.")).json()
    assert body["child_age_months"] == 1
    assert body["subject_age_override"] == 1
    assert coaching.generate.call_args.args[1] == 1


def test_age_is_taken_from_profile_only_when_no_message_or_follow_up_age_applies(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=18, completed_months=18, age_days=548)
    body = client.post("/coach", json=coaching_payload("Suggest a gentle play activity.")).json()
    assert body["child_age_months"] == 18
    assert body["subject_age_override"] is None
    assert coaching.generate.call_args.args[1] == 18


@pytest.mark.parametrize("paid,testing", [(True, False), (False, True)])
def test_health_context_is_not_sent_to_retrieval_or_duplicated_in_history_metadata(client, coaching_dependencies, monkeypatch, paid, testing):
    from backend.core.config import settings
    data, retrieval, coaching = coaching_dependencies
    monkeypatch.setattr(settings, "GEMINI_PAID_SERVICES_CONFIRMED", paid)
    monkeypatch.setattr(settings, "GEMINI_NONPERSONAL_TESTING_CONFIRMED", testing)
    data.get_child.return_value.update(use_health_details=True, health_details={"allergies": "PRIVATE_NOTE"})
    response = client.post("/coach", json=coaching_payload())
    assert response.status_code == 200
    assert coaching.generate.call_args.kwargs["profile_context"]["health_details"] == {"allergies": "PRIVATE_NOTE"}
    assert "PRIVATE_NOTE" not in str(retrieval.retrieve.call_args)
    stored = data.save_conversation_turn.call_args.args[5]
    assert stored["health_context_used"] is True
    assert "PRIVATE_NOTE" not in str(stored)


def test_provider_withdrawal_stops_health_context_from_reentering_via_history(client, coaching_dependencies, monkeypatch):
    from backend.core.config import settings
    data, _, coaching = coaching_dependencies
    monkeypatch.setattr(settings, "GEMINI_PAID_SERVICES_CONFIRMED", False)
    monkeypatch.setattr(settings, "GEMINI_NONPERSONAL_TESTING_CONFIRMED", False)
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": "PRIVATE_HISTORY"},
        {"role": "assistant", "text": "PRIVATE_REPLY", "status": "answered", "health_context_used": True},
    ]}
    assert client.post("/coach", json=coaching_payload()).status_code == 200
    assert "conversation_context" not in coaching.generate.call_args.kwargs


@pytest.mark.parametrize("choice,current_revision,reused", [(False, "a" * 32, False), (True, "b" * 32, False), (True, "a" * 32, True)])
def test_health_history_requires_current_notes_and_sharing_choice(client, coaching_dependencies, monkeypatch, choice, current_revision, reused):
    from backend.core.config import settings
    data, _, coaching = coaching_dependencies
    monkeypatch.setattr(settings, "GEMINI_PAID_SERVICES_CONFIRMED", True)
    data.get_child.return_value.update(use_health_details=choice, health_context_revision=current_revision)
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": "Play ideas?"},
        {"role": "assistant", "text": "An earlier suggestion.", "status": "answered",
         "health_context_used": True, "health_context_revision": "a" * 32},
    ]}
    assert client.post("/coach", json=coaching_payload()).status_code == 200
    assert ("conversation_context" in coaching.generate.call_args.kwargs) is reused


def test_coaching_saves_conversation_instead_of_duplicate_interaction(client, coaching_dependencies):
    data, _, coaching = coaching_dependencies
    response = client.post("/coach", json=coaching_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["conversation_id"] == "chat-1"
    assert body["message_id"] == "answer-1"
    assert body["interaction_id"] is None
    data.create_interaction.assert_not_called()
    coaching.generate.assert_called_once()
    args = data.save_conversation_turn.call_args.args
    assert args[:5] == ("account-a", "chat-1", "child-1", "Play ideas", None)
    assert args[5]["text"] == body["answer"]
    assert args[5]["status"] == "answered"
    assert args[5]["answer_basis"] == "general_information"
    assert args[5]["reference_status"] == "no_match"


def test_coaching_without_conversation_preserves_existing_storage(client, coaching_dependencies):
    data, _, _ = coaching_dependencies
    response = client.post("/coach", json={"child_id": "child-1", "question": "Play ideas"})
    assert response.status_code == 200
    assert response.json()["interaction_id"] == "interaction-1"
    data.create_interaction.assert_called_once()
    data.save_conversation_turn.assert_not_called()
    data.get_conversation.assert_not_called()


def test_wrong_conversation_is_rejected_before_model_calls(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.get_conversation.return_value = None
    assert client.post("/coach", json=coaching_payload()).status_code == 404
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()
    data.save_conversation_turn.assert_not_called()


def test_follow_up_uses_server_history_for_retrieval_and_generation(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    history = [{"role": "user", "text": "How can I talk during feeding?"},
               {"role": "assistant", "text": "Talk softly.", "status": "answered"}]
    data.get_conversation.return_value = {**conversation(), "messages": history}
    reference = RetrievedPassage("p1", "Talk with your baby.", "Talk", "Reference", 1,
                                 "https://example.test/reference", 1.0, "6-8 months", ["feeding"])
    retrieval.retrieve.return_value = [reference]
    coaching.generate.return_value = CoachingResult("Talk with your baby.", [reference])
    response = client.post("/coach", json={**coaching_payload("What else can I try?"),
        "conversation_context": [{"role": "assistant", "text": "BROWSER_SUPPLIED_HISTORY"}]})
    assert response.status_code == 200
    data.get_conversation.assert_called_once_with("account-a", "chat-1", 8, expected_child_id="child-1")
    assert "How can I talk during feeding?" in retrieval.retrieve.call_args.args[0]
    assert retrieval.retrieve.call_args.args[1] == 6
    assert retrieval.retrieve.call_args.kwargs["child_age_days"] == 183
    assert coaching.generate.call_args.args[0] == "What else can I try?"
    assert coaching.generate.call_args.kwargs["conversation_context"] == [
        {"role": "user", "text": history[0]["text"]}, {"role": "assistant", "text": history[1]["text"]},
    ]
    assert data.save_conversation_turn.call_args.args[3] == "What else can I try?"


def test_follow_up_retains_original_request_four_exchanges_back(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    topic = "How can I share a cloth picture book with my baby?"
    history = []
    for question in [topic, "More ideas", "Tell me more", "Anything else I can do?"]:
        history.extend([{"role": "user", "text": question},
                        {"role": "assistant", "text": "Talk together gently.", "status": "answered"}])
    data.get_conversation.return_value = {**conversation(), "messages": history}
    response = client.post("/coach", json=coaching_payload("What else can I try?"))
    assert response.status_code == 200
    data.get_conversation.assert_called_once_with("account-a", "chat-1", 8, expected_child_id="child-1")
    assert topic in retrieval.retrieve.call_args.args[0]
    assert len(coaching.generate.call_args.kwargs["conversation_context"]) == 8
    assert coaching.generate.call_args.kwargs["conversation_context"][0]["text"] == topic


def test_follow_up_preserves_explicit_subject_age_instead_of_different_profile_age(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.get_conversation.return_value = {**conversation(), "messages": [
        {"role": "user", "text": "How can I play with my 3-year-old?"},
        {"role": "assistant", "text": "Try simple pretend play.", "status": "answered"},
    ]}
    response = client.post("/coach", json=coaching_payload("What else can I try?"))
    assert response.status_code == 200
    assert response.json()["child_age_months"] == 36
    assert response.json()["response_kind"] == "age_out_of_scope"
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()
    assert data.save_conversation_turn.call_args.args[5]["child_age_months"] == 36


def test_named_clarification_retrieves_definitions_using_permitted_caregiver_context(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.get_child.return_value.update(age_months=0.5, completed_months=0, age_days=14)
    history = [
        {"role": "user", "text": "I am bathing my baby."},
        {"role": "assistant", "text": "Are you doing a full bath or top and tailing?", "status": "answered"},
    ]
    data.get_conversation.return_value = {**conversation(), "messages": history}
    reference = RetrievedPassage("definition", "Top and tailing means washing selected areas outside a bath.",
                                 "Top and tailing", "NHS", None, "https://www.nhs.uk/baby/bathing",
                                 0.75, "0 to under 12 months", ["bathing"])
    retrieval.retrieve.return_value = [reference]
    coaching.generate.return_value = CoachingResult(reference.text, [reference])
    question = "what is full bath, top and tailing?"
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["answer"] == reference.text
    assert response.json()["citations"][0]["passage_id"] == "definition"
    assert retrieval.retrieve.call_args.args[0] == question + "\nEarlier caregiver request: I am bathing my baby."
    assert retrieval.retrieve.call_args.kwargs["child_age_days"] == 14
    assert coaching.generate.call_args.args[0] == question
    data.save_conversation_turn.assert_called_once()


def test_unresolved_follow_up_does_not_generate_arbitrary_guidance(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    response = client.post("/coach", json=coaching_payload("What else can I try?"))
    assert response.status_code == 200
    assert response.json()["status"] == "no_evidence"
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()
    data.save_conversation_turn.assert_called_once()


def test_context_failure_is_not_silently_treated_as_an_empty_chat(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.get_conversation.side_effect = RuntimeError("PRIVATE_DATABASE_DETAILS")
    response = client.post("/coach", json=coaching_payload("What else can I try?"))
    assert response.status_code == 503
    assert "PRIVATE_DATABASE_DETAILS" not in response.text
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


def test_context_read_rejects_another_child_before_loading_messages():
    service = CaregiverDataService(MagicMock())
    reference = service._conversations("account-a").document.return_value
    reference.get.return_value.to_dict.return_value = {"child_id": "child-2"}
    assert service.get_conversation("account-a", "chat-1", 6, expected_child_id="child-1") is None
    reference.collection.assert_not_called()


@pytest.mark.parametrize("question,status", [
    ("My baby cannot breathe.", "escalated"),
    ("I feel depressed since giving birth.", "caregiver_support"),
])
def test_safety_messages_use_conversation_storage(client, coaching_dependencies, question, status):
    data, retrieval, coaching = coaching_dependencies
    response = client.post("/coach", json=coaching_payload(question))
    assert response.status_code == 200
    assert response.json()["status"] == status
    assert data.save_conversation_turn.call_args.args[-1]["status"] == status
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()
    data.get_conversation.assert_not_called()


def test_safety_referral_survives_conversation_storage_failure(client, coaching_dependencies):
    data, _, _ = coaching_dependencies
    data.save_conversation_turn.side_effect = RuntimeError("database unavailable")
    response = client.post("/coach", json=coaching_payload("My baby cannot breathe."))
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    assert response.json()["message_id"] is None


def test_urgent_turn_does_not_depend_on_previous_chat_or_history_availability(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    data.get_conversation.side_effect = RuntimeError("History unavailable")
    response = client.post("/coach", json=coaching_payload("My baby cannot keep his milk down."))
    assert response.status_code == 200
    assert response.json()["status"] == "escalated"
    assert "urgent medical care now" in response.json()["answer"]
    data.get_conversation.assert_not_called()
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


def test_explicit_diagnosis_request_is_saved_as_referral_not_generated(client, coaching_dependencies):
    data, retrieval, coaching = coaching_dependencies
    response = client.post("/coach", json=coaching_payload("Can you diagnose why my child is not talking?"))
    assert response.status_code == 200
    assert response.json()["response_kind"] == "professional_referral"
    assert data.save_conversation_turn.call_args.args[-1]["response_kind"] == "professional_referral"
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()


@pytest.mark.parametrize("answer,status", [
    ("Talk with your baby.", "answered"),
    ("Give 5 mg of medicine.", "safety_blocked"),
])
def test_conversation_storage_receives_only_checked_answer(client, coaching_dependencies, answer, status):
    data, retrieval, coaching = coaching_dependencies
    reference = RetrievedPassage("p1", "Talk with your baby.", "Talk", "Reference", 1,
                                 "https://example.test/reference", 1.0, "6-8 months", ["play"])
    retrieval.retrieve.return_value = [reference]
    coaching.generate.return_value = CoachingResult(answer, [reference])
    response = client.post("/coach", json=coaching_payload())
    assert response.status_code == 200
    assert response.json()["status"] == status
    saved = data.save_conversation_turn.call_args.args[-1]
    assert saved["text"] == (SAFE_RESPONSE if status == "safety_blocked" else answer)
    assert saved["citations"] == response.json()["citations"]


def test_conversation_deleted_during_generation_is_not_recreated(client, coaching_dependencies):
    data, _, _ = coaching_dependencies
    data.save_conversation_turn.side_effect = ValueError("Conversation not found")
    assert client.post("/coach", json=coaching_payload()).status_code == 404
    data.create_interaction.assert_not_called()


def test_conversation_storage_failure_returns_clear_error(client, coaching_dependencies):
    data, _, _ = coaching_dependencies
    data.save_conversation_turn.side_effect = RuntimeError("PRIVATE_DATABASE_DETAILS")
    response = client.post("/coach", json=coaching_payload())
    assert response.status_code == 503
    assert "PRIVATE_DATABASE_DETAILS" not in response.text


def test_feedback_targets_assistant_message(client, history_service):
    history_service.save_message_feedback.return_value = datetime.now(timezone.utc)
    response = client.post("/coach/answer-1/feedback", json={
        "conversation_id": "chat-1", "helpful": True, "comment": "Clear guidance",
    })
    assert response.status_code == 200
    assert response.json()["message_id"] == "answer-1"
    assert response.json()["interaction_id"] is None
    history_service.save_message_feedback.assert_called_once_with(
        "account-a", "chat-1", "answer-1", True, "Clear guidance",
    )
    history_service.save_feedback.assert_not_called()


def test_feedback_without_conversation_keeps_legacy_path(client, history_service):
    history_service.save_feedback.return_value = datetime.now(timezone.utc)
    assert client.post("/coach/interaction-1/feedback", json={"helpful": False}).status_code == 200
    history_service.save_feedback.assert_called_once_with("account-a", "interaction-1", False, None)
    history_service.save_message_feedback.assert_not_called()


def test_numeric_feedback_uses_owned_message_path(client, history_service):
    history_service.save_message_feedback.return_value = datetime.now(timezone.utc)
    response = client.post("/coach/answer-1/feedback", json={
        "conversation_id": "chat-1", "rating": 4, "reasons": ["unclear"],
    })
    assert response.status_code == 200
    assert response.json()["rating"] == 4
    assert response.json()["helpful"] is None
    history_service.save_message_feedback.assert_called_once_with(
        "account-a", "chat-1", "answer-1", None, None, rating=4, reasons=["unclear"],
    )
    history_service.save_feedback.assert_not_called()


def test_numeric_feedback_for_missing_message_is_not_saved(client, history_service):
    history_service.save_message_feedback.return_value = None
    assert client.post("/coach/missing/feedback", json={
        "conversation_id": "chat-1", "rating": 5,
    }).status_code == 404


def test_missing_assistant_message_rejects_feedback(client, history_service):
    history_service.save_message_feedback.return_value = None
    assert client.post("/coach/missing/feedback", json={
        "conversation_id": "chat-1", "helpful": True,
    }).status_code == 404


@pytest.fixture
def transactional_storage(monkeypatch):
    # Execute the transaction callback without connecting to Firestore.
    monkeypatch.setattr("backend.services.caregiver_data.firestore.transactional", lambda function: function)
    database = MagicMock()
    service = CaregiverDataService(database)
    children, conversations, interactions = MagicMock(), MagicMock(), MagicMock()
    children.document.return_value.get.return_value.to_dict.return_value = {}
    account = database.collection.return_value.document.return_value
    account.path = "users/account-a"
    account.get.return_value.to_dict.return_value = {}
    account.collection.side_effect = {"children": children, "conversations": conversations,
                                      "interactions": interactions}.__getitem__
    reference = conversations.document.return_value
    reference.get.return_value.to_dict.return_value = {"child_id": "child-1", "message_count": 0}
    reference.path = "users/account-a/conversations/chat-1"
    children.document.return_value.path = "users/account-a/children/child-1"
    interactions.document.return_value.path = "users/account-a/interactions/legacy-answer-1"
    interactions.document.return_value.id = "legacy-answer-1"
    reference.collection.return_value.document.return_value.path = "users/account-a/conversations/chat-1/messages/answer-1"

    def batch_get(references, **kwargs):
        for document in reversed(references):
            snapshot = document.get.return_value
            snapshot.reference = document
            yield snapshot
    database.get_all.side_effect = batch_get
    return service, database.transaction.return_value, reference, children


def test_turn_saves_two_ordered_messages_in_one_transaction(transactional_storage):
    service, transaction, reference, _ = transactional_storage
    question, answer = MagicMock(), MagicMock()
    answer.id = "answer-1"
    reference.collection.return_value.document.side_effect = [question, answer]
    saved_id = service.save_conversation_turn(
        "account-a", "chat-1", "child-1", "  Play\nideas  ", "play",
        {"text": "Talk softly.", "status": "answered"},
    )
    assert saved_id == "answer-1"
    writes = transaction.set.call_args_list
    assert len(writes) == 2
    assert writes[0].args[0] is question
    assert writes[0].args[1]["role"] == "user"
    assert writes[0].args[1]["sequence"] == 0
    assert writes[1].args[0] is answer
    assert writes[1].args[1]["role"] == "assistant"
    assert writes[1].args[1]["sequence"] == 1
    update = transaction.update.call_args.args[1]
    assert update["message_count"] == 2
    assert update["title"] == "Play ideas"
    service.client.get_all.assert_called_once_with(
        [reference, service._children("account-a").document("child-1"), service._account("account-a")],
        field_paths=("child_id", "message_count", "deleting"), transaction=transaction,
    )
    reference.get.assert_not_called()
    service._children("account-a").document("child-1").get.assert_not_called()


def test_follow_up_turn_preserves_title_and_increments_sequence(transactional_storage):
    service, transaction, reference, _ = transactional_storage
    reference.get.return_value.to_dict.return_value = {"child_id": "child-1", "message_count": 2}
    service.save_conversation_turn("account-a", "chat-1", "child-1", "More ideas?", None,
                                   {"text": "Sing softly."})
    assert transaction.set.call_args_list[0].args[1]["sequence"] == 2
    assert transaction.set.call_args_list[1].args[1]["sequence"] == 3
    assert "title" not in transaction.update.call_args.args[1]


@pytest.mark.parametrize("missing", ["conversation", "child", "wrong_child", "deleting_conversation", "deleting_child"])
def test_turn_rechecks_parent_ownership_before_writing(transactional_storage, missing):
    service, transaction, reference, children = transactional_storage
    if missing == "conversation":
        reference.get.return_value.exists = False
    elif missing == "child":
        children.document.return_value.get.return_value.exists = False
    elif missing == "wrong_child":
        reference.get.return_value.to_dict.return_value = {"child_id": "child-2"}
    elif missing == "deleting_conversation":
        reference.get.return_value.to_dict.return_value = {"child_id": "child-1", "deleting": True}
    else:
        children.document.return_value.get.return_value.to_dict.return_value = {"deleting": True}
    with pytest.raises(ValueError, match="Conversation not found"):
        service.save_conversation_turn("account-a", "chat-1", "child-1", "Play ideas", None,
                                       {"text": "Talk softly."})
    transaction.set.assert_not_called()
    transaction.update.assert_not_called()


@pytest.mark.parametrize("role", ["assistant", "user"])
def test_storage_feedback_only_updates_assistant_messages(transactional_storage, role):
    service, transaction, reference, _ = transactional_storage
    message = reference.collection.return_value.document.return_value
    message.get.return_value.to_dict.return_value = {"role": role}
    recorded_at = service.save_message_feedback("account-a", "chat-1", "answer-1", True, " Clear ")
    service.client.get_all.assert_called_once_with(
        [reference, message, service._account("account-a")], field_paths=("role", "deleting"), transaction=transaction,
    )
    reference.get.assert_not_called()
    message.get.assert_not_called()
    if role == "assistant":
        assert recorded_at is not None
        feedback = transaction.update.call_args.args[1]["feedback"]
        assert feedback["comment"] == "Clear"
        assert feedback["helpful"] is True
    else:
        assert recorded_at is None
        transaction.update.assert_not_called()


def test_numeric_feedback_edit_replaces_previous_values_without_private_review_state(transactional_storage):
    service, transaction, reference, _ = transactional_storage
    message = reference.collection.return_value.document.return_value
    message.get.return_value.to_dict.return_value = {
        "role": "assistant", "feedback": {"rating": 1, "reasons": ["unclear"], "review_status": "resolved"},
    }
    saved = service.save_message_feedback("account-a", "chat-1", "answer-1", None, None,
                                         rating=5, reasons=[])
    feedback = transaction.update.call_args.args[1]["feedback"]
    assert feedback["rating"] == 5
    assert feedback["reasons"] == []
    assert feedback["comment"] is None
    assert feedback["recorded_at"] == saved
    assert "review_status" not in feedback


@pytest.mark.parametrize("failure", ["missing_reply", "duplicate_reply", "foreign_reply", "transport_error"])
def test_invalid_transaction_batch_never_writes_partial_turns(transactional_storage, failure):
    from types import SimpleNamespace

    service, transaction, reference, children = transactional_storage
    def broken(references, **kwargs):
        snapshot = reference.get.return_value
        snapshot.reference = reference
        yield snapshot
        if failure == "duplicate_reply":
            yield snapshot
        elif failure == "foreign_reply":
            yield SimpleNamespace(reference=SimpleNamespace(path="users/another-account/children/child-1"))
        elif failure == "transport_error":
            raise RuntimeError("Batch read failed.")
    service.client.get_all.side_effect = broken
    with pytest.raises(RuntimeError):
        service.save_conversation_turn("account-a", "chat-1", "child-1", "Play ideas", None,
                                       {"text": "Talk softly."})
    transaction.set.assert_not_called()
    transaction.update.assert_not_called()


@pytest.mark.parametrize("unavailable", ["missing_child", "deleting_child", "missing_account", "deleting_account"])
def test_legacy_interaction_cannot_restore_deleted_child_data(transactional_storage, unavailable):
    service, transaction, _, children = transactional_storage
    account = service._account("account-a")
    if unavailable == "missing_child":
        children.document.return_value.get.return_value.exists = False
    elif unavailable == "deleting_child":
        children.document.return_value.get.return_value.to_dict.return_value = {"deleting": True}
    elif unavailable == "missing_account":
        account.get.return_value.exists = False
    else:
        account.get.return_value.to_dict.return_value = {"deleting": True}
    with pytest.raises(ValueError, match="Child profile not found"):
        service.create_interaction("account-a", "child-1", "Private question", None,
                                   "Private answer", [])
    transaction.create.assert_not_called()


def test_legacy_interaction_rechecks_account_and_child_in_the_write_transaction(transactional_storage):
    service, transaction, _, children = transactional_storage
    identifier = service.create_interaction("account-a", "child-1", "Question", None, "Answer", [])
    assert identifier == "legacy-answer-1"
    service.client.get_all.assert_called_once_with(
        [service._account("account-a"), children.document("child-1")],
        field_paths=("deleting",), transaction=transaction,
    )
    assert transaction.create.call_args.args[1]["question"] == "Question"


@pytest.mark.parametrize("method", ["create_conversation", "save_conversation_turn", "update_child", "create_child"])
def test_account_deletion_barrier_blocks_child_owned_writes(transactional_storage, method):
    from datetime import date

    service, transaction, _, _ = transactional_storage
    service._account("account-a").get.return_value.to_dict.return_value = {"deleting": True}
    if method == "create_conversation":
        assert service.create_conversation("account-a", "child-1") is None
    elif method == "save_conversation_turn":
        with pytest.raises(ValueError, match="Conversation not found"):
            service.save_conversation_turn("account-a", "chat-1", "child-1", "Question", None,
                                           {"text": "Answer"})
    elif method == "update_child":
        assert service.update_child("account-a", "child-1", {"name": "Changed"}) is None
    else:
        with pytest.raises(ValueError, match="Account data is unavailable"):
            service.create_child("account-a", "Example", date(2026, 5, 1), None)
    transaction.create.assert_not_called()
    transaction.set.assert_not_called()
    transaction.update.assert_not_called()


@pytest.mark.asyncio
async def test_legacy_generation_finishing_after_child_deletion_cannot_recreate_private_data(transactional_storage):
    import asyncio
    from threading import Event
    from types import SimpleNamespace
    from starlette.requests import Request
    from fastapi import HTTPException
    from backend.api.v1.endpoints.coaching import run_coaching
    from backend.schemas.coaching import CoachingRequest

    service, transaction, _, children = transactional_storage
    service.get_child = MagicMock(return_value={"age_months": 6, "completed_months": 6,
                                                "age_days": 183, "in_scope": True})
    child = children.document.return_value
    children.where.return_value.stream.return_value = []
    service._interactions("account-a").where.return_value.stream.return_value = []
    service._conversations("account-a").where.return_value.stream.return_value = []
    child.delete.side_effect = lambda: setattr(child.get.return_value, "exists", False)
    entered, release = Event(), Event()

    def generate(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return CoachingResult("Point to a large picture and pause for your baby's interest.", [],
                              answer_basis="general_information")

    retrieval = MagicMock()
    retrieval.retrieve.return_value = []
    task = asyncio.create_task(run_coaching(
        CoachingRequest(child_id="child-1", question="Suggest a quiet way to share a picture book."),
        Request({"type": "http", "headers": [], "app": SimpleNamespace(state=SimpleNamespace(
            request_admission=RequestAdmission(),
        ))}),
        {"uid": "account-a"}, service, retrieval, SimpleNamespace(generate=generate),
    ))
    try:
        assert await asyncio.to_thread(entered.wait, 1)
        assert service.delete_child("account-a", "child-1") is True
        release.set()
        with pytest.raises(HTTPException) as error:
            await task
        assert error.value.status_code == 404
        transaction.create.assert_not_called()
        transaction.set.assert_not_called()
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("question", [
    "My nine-day-old has become floppy and will not wake enough to feed.",
    "My child seems unusually limp.",
])
def test_loss_of_responsiveness_never_waits_for_history_or_generation(client, coaching_dependencies, question):
    data, retrieval, coaching = coaching_dependencies
    data.get_conversation.side_effect = RuntimeError("Unavailable")
    response = client.post("/coach", json={**coaching_payload(question), "support_country": "KE"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "escalated"
    assert body["support_resources"]
    retrieval.retrieve.assert_not_called()
    coaching.generate.assert_not_called()
