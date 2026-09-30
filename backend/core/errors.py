"""Erro de aplicação com código estável e mensagem em português, pronta para exibir."""


class AppError(Exception):
    code: str = "UNKNOWN"
    http_status: int = 500
    default_message: str = "Ocorreu um erro inesperado. Tente novamente."

    def __init__(self, message: str | None = None, *, code: str | None = None, http_status: int | None = None):
        self.code = code or self.code
        self.message = message or self.default_message
        if http_status is not None:
            self.http_status = http_status
        super().__init__(self.message)

    def as_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}
