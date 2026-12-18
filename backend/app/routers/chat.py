from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_current_student
from app.schemas.chat import ChatAsk, ChatReply, ChatMessage
from app.services import chat_store, reply_engine

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/ask", response_model=ChatReply)
def ask(payload: ChatAsk, student: dict = Depends(get_current_student)) -> dict:
    if payload.phone_number != student["phone_number"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only send messages for your own number",
        )

    result = chat_store.answer_message(student["phone_number"], payload.message_text)

    if "user_message" in result and "bot_message" in result:
        result["user_message"]["sender"] = "user"
        result["bot_message"]["sender"] = "bot"
        return result

    now = datetime.now(timezone.utc)
    student_id = student["student_id"]
    reply = result.get("reply") or ""
    intent = result.get("intent")
    return {
        "user_message": ChatMessage(
            log_id=str(result.get("log_id") or ""),
            student_id=student_id,
            sender="user",
            message_text=payload.message_text,
            intent_type=None,
            sentiment_score=(
                result.get("sentiment_score")
                if result.get("sentiment_score") is not None
                else (reply_engine.NEGATIVE_SCORE if result.get("flagged") else None)
            ),
            timestamp=now,
        ).model_dump(),
        "bot_message": ChatMessage(
            log_id=str(result.get("log_id") or ""),
            student_id=student_id,
            sender="bot",
            message_text=reply,
            intent_type=intent,
            sentiment_score=None,
            timestamp=now,
        ).model_dump(),
        "sources": [],
        "routing": result.get("routing") or "fallback",
    }
