
RED = "\033[31m"
YELLOW = "\033[33m"
RESET = "\033[0m"

def alert_message(message) -> None:
    text = f"{RED}{message}{RESET}"
    print(text)

def warning_message(message: str) -> None:
    text = f"{YELLOW}{message}{RESET}"
    print(text)
