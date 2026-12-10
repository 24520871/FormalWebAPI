def can_access(user_id: int, owner_id: int, admin: bool) -> bool:
    return admin or user_id == owner_id
