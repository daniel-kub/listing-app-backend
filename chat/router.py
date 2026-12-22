from typing import Annotated

from fastapi import APIRouter, Depends, Query, WebSocket, status  # type: ignore

from auth.session import get_current_user
from chat.conversations import (
    ConversationQuery,
    MessageQuery,
    NewMessage,
    ReadData,
    StartConversation,
    get_conversation,
    list_conversations,
    list_messages,
    mark_read,
    send_message,
    start_conversation,
    unread_count,
)
from chat.hub import serve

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


@router.put("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def read_endpoint(conversation_id: str, data: ReadData, user=Depends(get_current_user)):
    mark_read(user["user_id"], conversation_id, data.message_id)
