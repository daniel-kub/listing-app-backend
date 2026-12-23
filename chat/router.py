from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile, WebSocket, status  # type: ignore

from auth.session import get_current_user
from chat.conversations import (
    ConversationQuery,
    ImageMessage,
    MessageQuery,
    NewMessage,
    ReadData,
    StartConversation,
    StartImageConversation,
    get_conversation,
    list_conversations,
    list_messages,
    mark_read,
    send_message,
    start_conversation,
    unread_count,
)
from chat.hub import serve
from chat.images import message_image

router = APIRouter(prefix="/api/chat", tags=["chat"])


# Logowanie pierwszą ramką, patrz chat/hub.py.
@router.websocket("/ws")
async def chat_socket(websocket: WebSocket):
    await serve(websocket)


@router.get("")
def conversations_endpoint(query: Annotated[ConversationQuery, Query()], user=Depends(get_current_user)):
    return list_conversations(user["user_id"], query)


@router.post("", status_code=status.HTTP_201_CREATED)
def start_endpoint(data: StartConversation, user=Depends(get_current_user)):
    return start_conversation(user["user_id"], data)


# Zdjęcia osobno, jako multipart. Zwykłe `def`: kompresja jest CPU-bound, FastAPI uruchomi ją w puli wątków.
@router.post("/image", status_code=status.HTTP_201_CREATED)
def start_with_image_endpoint(
    data: Annotated[StartImageConversation, Form()], image: Annotated[UploadFile, File()],
    user=Depends(get_current_user),
):
    return start_conversation(user["user_id"], data, image)


# Przed `/{conversation_id}`: inaczej "unread" zostałoby wzięte za id rozmowy.
@router.get("/unread")
def unread_endpoint(user=Depends(get_current_user)):
    return unread_count(user["user_id"])


@router.get("/{conversation_id}")
def conversation_endpoint(conversation_id: str, user=Depends(get_current_user)):
    return get_conversation(user["user_id"], conversation_id)


@router.get("/{conversation_id}/messages")
def messages_endpoint(conversation_id: str, query: Annotated[MessageQuery, Query()], user=Depends(get_current_user)):
    return list_messages(user["user_id"], conversation_id, query)


@router.post("/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
def send_endpoint(conversation_id: str, data: NewMessage, user=Depends(get_current_user)):
    return send_message(user["user_id"], conversation_id, data)


@router.post("/{conversation_id}/messages/image", status_code=status.HTTP_201_CREATED)
def send_image_endpoint(
    conversation_id: str, data: Annotated[ImageMessage, Form()], image: Annotated[UploadFile, File()],
    user=Depends(get_current_user),
):
    return send_message(user["user_id"], conversation_id, data, image)


@router.get("/{conversation_id}/messages/{message_id}/image")
def image_endpoint(
    conversation_id: str, message_id: Annotated[int, Path(gt=0, lt=2**63)], user=Depends(get_current_user)
):
    return message_image(user["user_id"], conversation_id, message_id)


@router.put("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def read_endpoint(conversation_id: str, data: ReadData, user=Depends(get_current_user)):
    mark_read(user["user_id"], conversation_id, data.message_id)
