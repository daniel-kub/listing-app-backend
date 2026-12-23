from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query, Request, status  # type: ignore

from admin.catalog import (
    CategoryFiltersData,
    CreateCategoryData,
    CreateFilterData,
    RenameData,
    UpdateFilterData,
    create_category,
    create_filter,
    delete_category,
    delete_filter,
    list_categories,
    list_filters,
    rename_category,
    set_category_filters,
    update_filter,
)
from admin.listings import (
    AdminListingQuery,
    VerdictData,
    delete_any_listing,
    get_any_listing,
    list_all_listings,
    set_verdict,
)
from admin.reports import (
    ReportMessageQuery,
    ReportQuery,
    ReportStatusData,
    get_report,
    list_reports,
    report_messages,
    set_report_status,
)
from admin.stats import stats
from admin.users import (
    CreateUserData,
    UserQuery,
    UserStateData,
    ban_user,
    create_user,
    get_user,
    list_users,
    logout_user,
    set_user_state,
    unban_user,
)
from auth.login import LoginData, login
from auth.session import get_current_admin
from chat.images import reported_image

# Logowanie jest na osobnym routerze, żeby każdy nowy endpoint w `_protected`
# automatycznie wymagał admina.
router = APIRouter(prefix="/api/admin", tags=["admin"])
_protected = APIRouter(dependencies=[Depends(get_current_admin)])


@router.post("/login")
def admin_login_endpoint(data: LoginData, request: Request):
    return login(data, request.headers.get("user-agent"), request.client.host, require_admin=True)


@_protected.get("/stats")
def stats_endpoint():
    return stats()


@_protected.get("/users")
def users_endpoint(query: Annotated[UserQuery, Query()]):
    return list_users(query)


@_protected.post("/users", status_code=status.HTTP_201_CREATED)
def create_user_endpoint(data: CreateUserData, background_task: BackgroundTasks):
    return create_user(data, background_task)


@_protected.get("/users/{user_id}")
def user_endpoint(user_id: str):
    return get_user(user_id)


@_protected.put("/users/{user_id}/state")
def user_state_endpoint(user_id: str, data: UserStateData, admin=Depends(get_current_admin)):
    return set_user_state(admin["user_id"], user_id, data.state)


@_protected.put("/users/{user_id}/ban", status_code=status.HTTP_204_NO_CONTENT)
def ban_endpoint(user_id: str, admin=Depends(get_current_admin)):
    ban_user(admin["user_id"], user_id)


@_protected.delete("/users/{user_id}/ban", status_code=status.HTTP_204_NO_CONTENT)
def unban_endpoint(user_id: str):
    unban_user(user_id)


@_protected.delete("/users/{user_id}/sessions", status_code=status.HTTP_204_NO_CONTENT)
def logout_user_endpoint(user_id: str):
    logout_user(user_id)


@_protected.get("/listings")
def listings_endpoint(query: Annotated[AdminListingQuery, Query()]):
    return list_all_listings(query)


@_protected.get("/listings/{listing_id}")
def listing_endpoint(listing_id: str):
    return get_any_listing(listing_id)


@_protected.put("/listings/{listing_id}/verdict")
def verdict_endpoint(listing_id: str, data: VerdictData):
    return set_verdict(listing_id, data)


@_protected.delete("/listings/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_listing_endpoint(listing_id: str):
    delete_any_listing(listing_id)


@_protected.get("/reports")
def reports_endpoint(query: Annotated[ReportQuery, Query()]):
    return list_reports(query)


@_protected.get("/reports/{report_id}")
def report_endpoint(report_id: str):
    return get_report(report_id)


@_protected.get("/reports/{report_id}/messages")
def report_messages_endpoint(report_id: str, query: Annotated[ReportMessageQuery, Query()]):
    return report_messages(report_id, query)


@_protected.get("/reports/{report_id}/messages/{message_id}/image")
def report_image_endpoint(report_id: str, message_id: Annotated[int, Path(gt=0, lt=2**63)]):
    return reported_image(report_id, message_id)


@_protected.put("/reports/{report_id}/status")
def report_status_endpoint(report_id: str, data: ReportStatusData, admin=Depends(get_current_admin)):
    return set_report_status(admin["user_id"], report_id, data)


@_protected.get("/categories")
def categories_endpoint():
    return list_categories()


@_protected.post("/categories", status_code=status.HTTP_201_CREATED)
def create_category_endpoint(data: CreateCategoryData):
    return create_category(data)


@_protected.patch("/categories/{category_id}")
def rename_category_endpoint(category_id: int, data: RenameData):
    return rename_category(category_id, data)


@_protected.put("/categories/{category_id}/filters")
def category_filters_endpoint(category_id: int, data: CategoryFiltersData, force: bool = False):
    return set_category_filters(category_id, data, force)


@_protected.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category_endpoint(category_id: int):
    delete_category(category_id)


@_protected.get("/filters")
def filters_endpoint():
    return list_filters()


@_protected.post("/filters", status_code=status.HTTP_201_CREATED)
def create_filter_endpoint(data: CreateFilterData):
    return create_filter(data)


@_protected.patch("/filters/{filter_id}")
def update_filter_endpoint(filter_id: int, data: UpdateFilterData, force: bool = False):
    return update_filter(filter_id, data, force)


@_protected.delete("/filters/{filter_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_filter_endpoint(filter_id: int, force: bool = False):
    delete_filter(filter_id, force)


router.include_router(_protected)
