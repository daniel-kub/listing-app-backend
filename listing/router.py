from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status  # type: ignore

from auth.session import get_current_user
from listing.browse import MAX_PAGE_SIZE, list_listings
from listing.categories import category_tree
from listing.create import CreateListingForm, create_listing
from listing.manage import UpdateListingBody, delete_listing, get_listing, update_listing

router = APIRouter(prefix="/api/listing", tags=["listing"])


@router.get("/categories", dependencies=[Depends(get_current_user)])
def categories():
    return category_tree()


@router.get("")
def listings(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    mine: bool = False,
    user=Depends(get_current_user),
):
    return list_listings(user["user_id"], limit, offset, mine)


# Zwykłe `def`: kompresja zdjęć jest CPU-bound, FastAPI uruchomi to w puli wątków.
@router.post("", status_code=status.HTTP_201_CREATED)
def new_listing(
    data: Annotated[CreateListingForm, Form()],
    images: Annotated[list[UploadFile] | None, File()] = None,
    user=Depends(get_current_user),
):
    return create_listing(user["user_id"], data, images or [])


# Po `/categories`: inaczej "categories" zostałoby potraktowane jako `listing_id`.
@router.get("/{listing_id}")
def listing_details(listing_id: str, user=Depends(get_current_user)):
    return get_listing(user["user_id"], listing_id)


@router.patch("/{listing_id}")
def edit_listing(listing_id: str, data: UpdateListingBody, user=Depends(get_current_user)):
    return update_listing(user["user_id"], listing_id, data)


@router.delete("/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_listing(listing_id: str, user=Depends(get_current_user)):
    delete_listing(user["user_id"], listing_id)
