"""Errors the public API raises. Codes are stable for callers."""


class JethroError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)

    def to_dict(self) -> dict:
        return {"code": self.code, "message": str(self)}
