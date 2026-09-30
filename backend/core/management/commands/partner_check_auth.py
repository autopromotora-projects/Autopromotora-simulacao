from django.core.management.base import BaseCommand, CommandError

from core.errors import AppError
from integrations.base import registry

from ..partner_login import login


class Command(BaseCommand):
    help = "Testa a autenticação com um parceiro."

    def add_arguments(self, parser):
        parser.add_argument("partner")

    def handle(self, partner, **options):
        try:
            info = registry.get_partner(partner)
            login(info)
        except AppError as exc:
            raise CommandError(f"{exc.code}: {exc.message} {getattr(exc, 'original', '')}".strip())
        self.stdout.write(self.style.SUCCESS(f"{partner}: autenticação OK"))
