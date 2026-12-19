import uuid

from search_rag.models import ChatLog
from search_rag.tests.test_chat_api import ANSWERABLE


def test_session_id_is_saved_on_chat_log(api):
    session_id = str(uuid.uuid4())

    request_body = {"question": ANSWERABLE, "session_id": session_id}
    body = api.post("/api/chat/", request_body, format="json").json()

    assert str(ChatLog.objects.get(pk=body["chat_log_id"]).session_id) == session_id


def test_session_id_is_null_when_omitted(api):
    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert ChatLog.objects.get(pk=body["chat_log_id"]).session_id is None
