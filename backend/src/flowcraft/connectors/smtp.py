import smtplib
import socket
import ssl
from email.message import EmailMessage

from flowcraft.connectors.destinations import public_address
from flowcraft.connectors.http import ProviderError


class SMTPAdapter:
    def __init__(self, credentials):
        self.credentials = credentials

    def connect(self):
        host = self.credentials["host"]
        port = int(self.credentials["port"])
        address = public_address(host, port)
        tls = ssl.create_default_context()

        class StartTLS(smtplib.SMTP):
            def _get_socket(self, host, port, timeout):
                return socket.create_connection((address, port), timeout)

        class ImplicitTLS(smtplib.SMTP_SSL):
            def _get_socket(self, host, port, timeout):
                return self.context.wrap_socket(
                    socket.create_connection((address, port), timeout), server_hostname=host
                )

        smtp = (
            ImplicitTLS(host, port, timeout=10, context=tls)
            if port == 465
            else StartTLS(host, port, timeout=10)
        )
        try:
            if port != 465:
                smtp.ehlo()
                smtp.starttls(context=tls)
                smtp.ehlo()
            smtp.login(self.credentials["username"], self.credentials["password"])
            return smtp
        except (OSError, smtplib.SMTPException):
            smtp.close()
            raise

    def test_connection(self) -> str:
        try:
            smtp = self.connect()
        except (OSError, smtplib.SMTPException) as error:
            raise ProviderError(
                "smtp_connection_failed", "Check the SMTP host, TLS settings and credentials."
            ) from error
        smtp.close()
        return self.credentials["from_address"]

    def execute(self, node_type, operation, config, artifacts):
        if operation == "test_connection":
            self.test_connection()
            return {"connected": True}
        email = EmailMessage()
        email["From"] = self.credentials["from_address"]
        email["To"] = ", ".join(config["to"])
        email["Subject"] = config["subject"]
        email.set_content(
            config["body"], subtype="html" if config.get("format") == "html" else "plain"
        )
        try:
            smtp = self.connect()
        except (OSError, smtplib.SMTPException) as error:
            raise ProviderError(
                "smtp_connection_failed", "Check the SMTP host, TLS settings and credentials."
            ) from error
        try:
            refused = smtp.send_message(email)
        except (
            smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused,
            smtplib.SMTPDataError,
        ) as error:
            raise ProviderError(
                "smtp_mail_rejected", "The SMTP server rejected the message."
            ) from error
        except (OSError, smtplib.SMTPException) as error:
            raise ProviderError(
                "smtp_write_needs_review",
                "The server did not confirm the delivery.",
                uncertain=True,
            ) from error
        finally:
            smtp.close()
        return {
            "accepted_recipients": [address for address in config["to"] if address not in refused]
        }
