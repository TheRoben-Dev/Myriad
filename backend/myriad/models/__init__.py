"""Finding, downloading and storing models."""


class ModelError(Exception):
    """A problem the user can be told about. The code maps to a translated text."""

    def __init__(self, code: str, detail: str = "", **values):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail
        self.values = values

    def as_dict(self) -> dict:
        return {"code": self.code, "detail": self.detail, "values": self.values}
