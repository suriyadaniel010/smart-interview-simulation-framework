from app.config import settings


def is_admin_email(email: str) -> bool:
    return email.strip().lower() in settings.admin_email_list
