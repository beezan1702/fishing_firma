from hmac import compare_digest

from flask import current_app, session


def sign_in(login, password):
    if not isinstance(login, str) or not isinstance(password, str):
        return False
    correct_login = compare_digest(login.encode(), current_app.config["ADMIN_LOGIN"].encode())
    correct_password = compare_digest(password.encode(), current_app.config["ADMIN_PASSWORD"].encode())
    if correct_login and correct_password:
        session.clear()
        session["user"] = login
        return True
    return False
