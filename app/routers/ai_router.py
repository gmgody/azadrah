"""AI hub endpoints: catalogue, status, and the chat call with fallback + budget."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..config import settings
from ..deps import CurrentUser, DbSession
from ..models import AiConversation, AiMessage
from ..services import ai

router = APIRouter(prefix="/api/ai", tags=["ai"])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=6000)
    provider: str = Field(default="", max_length=40)
    model: str = Field(default="", max_length=80)
    conversation_id: int | None = None


@router.get("/catalog")
def catalog(db: DbSession):
    ready = ai.configured_slugs(db)
    return {"providers": ai.catalog(db), "configured": ready,
            "count": len(ai.PROVIDERS), "configured_count": len(ready),
            "fallback_order": ai.FALLBACK_ORDER,
            "degradation": "fallback-chain" if ready else "no-provider-configured"}


@router.get("/status")
def status(db: DbSession):
    ready = ai.configured_slugs(db)
    return {"ready": bool(ready), "configured_providers": ready,
            "registered_providers": len(ai.PROVIDERS),
            "hint": "" if ready else "مالک سایت باید کلید حداقل یک ارائه‌دهنده را ثبت کند "
                                     "(بیشترشان سهمیهٔ رایگان دارند)."}


@router.post("/chat")
def chat(payload: ChatIn, user: CurrentUser, db: DbSession):
    left = ai.daily_budget_left(user)
    if left <= 0:
        raise HTTPException(429, f"سهمیهٔ روزانهٔ شما ({settings.ai_daily_limit} پیام) تمام شده است؛ "
                                 f"فردا از سر گرفته می‌شود.")

    messages: list[dict] = [{"role": "system",
                             "content": "تو دستیار فارسی‌زبان سایت آزادراه هستی. کوتاه، دقیق و مفید پاسخ بده. "
                                        "دربارهٔ مسائل فنی کانفیگ/شبکه راهنمایی کن و هیچ‌گاه شماره کارت یا "
                                        "اطلاعات خصوصی کاربران را تکرار نکن."}]
    convo = None
    if payload.conversation_id:
        convo = db.get(AiConversation, payload.conversation_id)
        if convo is None or convo.user_id != user.id:
            raise HTTPException(404, "گفتگو یافت نشد.")
        history = db.scalars(select(AiMessage).where(AiMessage.conversation_id == convo.id)
                             .order_by(AiMessage.id.desc()).limit(12)).all()[::-1]
        messages += [{"role": m.role, "content": m.content} for m in history
                     if m.role in {"user", "assistant"}]
    messages.append({"role": "user", "content": payload.message})

    try:
        result = ai.chat(db, user, messages, preferred=payload.provider, model=payload.model)
    except ai.ProviderError as exc:
        db.commit()
        raise HTTPException(exc.status or 503, {
            "error": exc.message,
            "hint": "کلیدهای ارائه‌دهنده‌ها را بررسی کنید؛ زنجیرهٔ جایگزین همه را امتحان کرد.",
            "attempts": [],
        }) from exc

    if convo is None:
        convo = AiConversation(user_id=user.id, title=payload.message[:60],
                               provider=result["provider"], model=result["model"])
        db.add(convo)
        db.flush()
    db.add(AiMessage(conversation_id=convo.id, role="user", content=payload.message))
    db.add(AiMessage(conversation_id=convo.id, role="assistant", content=result["reply"],
                     provider=result["provider"], model=result["model"],
                     latency_ms=result["latency_ms"]))
    remaining = ai.consume_budget(user)
    db.commit()
    return {"conversation_id": convo.id, **result, "ai_remaining": remaining}


@router.get("/conversations")
def conversations(user: CurrentUser, db: DbSession):
    rows = db.scalars(select(AiConversation).where(AiConversation.user_id == user.id)
                      .order_by(AiConversation.id.desc()).limit(20)).all()
    return [{"id": r.id, "title": r.title, "provider": r.provider, "model": r.model,
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]


@router.get("/conversations/{convo_id}")
def conversation(convo_id: int, user: CurrentUser, db: DbSession):
    convo = db.get(AiConversation, convo_id)
    if convo is None or convo.user_id != user.id:
        raise HTTPException(404, "گفتگو یافت نشد.")
    rows = db.scalars(select(AiMessage).where(AiMessage.conversation_id == convo.id)
                      .order_by(AiMessage.id)).all()
    return [{"role": m.role, "content": m.content, "provider": m.provider,
             "model": m.model, "at": m.created_at.isoformat() if m.created_at else None}
            for m in rows]
