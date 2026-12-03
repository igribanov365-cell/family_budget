from dataclasses import dataclass


@dataclass
class User:
    user_id: int
    login: str
    password_hash: str
    username: str
    role: str
