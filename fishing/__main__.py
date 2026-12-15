import os

from . import create_app


def main():
    app = create_app()
    try:
        port = int(os.getenv("APP_PORT", "5000"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise SystemExit("APP_PORT должен содержать номер порта от 1 до 65535.") from None
    app.run(host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
