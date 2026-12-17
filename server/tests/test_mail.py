import smtplib
from email.message import EmailMessage

import pytest

from ggskills.mail import SmtpMailer
from tests.api.helpers import api_settings


@pytest.mark.parametrize(("port", "kind"), [(587, "SMTP"), (465, "SMTP_SSL")])
async def test_a_code_goes_out_encrypted(monkeypatch, port, kind):
    done: list[object] = []

    class Server:
        def __init__(self, host: str, port: int, **kwargs: object) -> None:
            done.append((host, port))

        def __enter__(self) -> Server:
            return self

        def __exit__(self, *exc: object) -> None:
            done.append("quit")

        def starttls(self, **kwargs: object) -> None:
            done.append("tls")

        def login(self, user: str, password: str) -> None:
            done.append((user, password))

        def send_message(self, message: EmailMessage) -> None:
            done.append(message)

    monkeypatch.setattr(smtplib, kind, Server)
    settings = api_settings(
        smtp_host="smtp.test", smtp_port=port, smtp_user="u", smtp_password="p", email_from="GG Skills <login@gg.test>"
    )
    await SmtpMailer(settings).send_code("ann@example.com", "042042")
    message = done.pop(-2)
    assert done == [("smtp.test", port), *(["tls"] if port == 587 else []), ("u", "p"), "quit"]
    assert isinstance(message, EmailMessage)
    assert (message["To"], message["From"]) == ("ann@example.com", "GG Skills <login@gg.test>")
    assert message["Subject"] == "042042 is your GG Skills code"
    assert message.get_content().startswith("042042\n")
