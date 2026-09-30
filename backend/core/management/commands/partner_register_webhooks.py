from django.core.management.base import BaseCommand, CommandError

from core.errors import AppError
from integrations.base import registry

from ..partner_login import login


class Command(BaseCommand):
    help = "Registra no parceiro as URLs de webhook deste backend."

    def add_arguments(self, parser):
        parser.add_argument("partner")
        parser.add_argument("--base-url", required=True, help="URL pública, ex.: https://abc.ngrok-free.app")

    def handle(self, partner, base_url, **options):
        try:
            info = registry.get_partner(partner)
        except AppError as exc:
            raise CommandError(exc.message)
        secret = info.webhook_secret()
        if not secret:
            raise CommandError(f"Defina {partner.upper()}_WEBHOOK_SECRET no .env.")
        if info.register_webhook is None or not info.webhook_events:
            raise CommandError(f"{partner} não tem webhooks para registrar.")
        try:
            login(info)
        except AppError as exc:
            raise CommandError(f"{exc.code}: {exc.message} {getattr(exc, 'original', '')}".strip())
        for event in info.webhook_events:
            url = f"{base_url.rstrip('/')}/webhooks/{partner}/{event}/{secret}/"
            try:
                info.register_webhook(event, url)
            except AppError as exc:
                raise CommandError(f"{event}: {exc.code}: {exc.message} {getattr(exc, 'original', '')}".strip())
            self.stdout.write(self.style.SUCCESS(f"{event}: registrado em {url.replace(secret, '***')}"))
