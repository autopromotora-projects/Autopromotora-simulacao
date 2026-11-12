from django.core.management.base import BaseCommand, CommandError

from core.api.auth import hash_key, new_key
from core.models import ApiClient


class Command(BaseCommand):
    help = "Chaves de API de integradores terceiros: create <nome> | list | revoke <nome> | rotate <nome>."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["create", "list", "revoke", "rotate"])
        parser.add_argument("name", nargs="?")

    def handle(self, action, name, **options):
        if action == "list":
            for c in ApiClient.objects.order_by("name"):
                self.stdout.write(f"{c.name}\t{'ativo' if c.active else 'revogado'}\t{c.created_at:%Y-%m-%d}")
            return
        if not name:
            raise CommandError(f"Informe o nome do integrador: api_clients {action} <nome>")
        if action == "create":
            if ApiClient.objects.filter(name=name).exists():
                raise CommandError(f"{name} já existe (use rotate para gerar outra chave).")
            key = new_key()
            ApiClient.objects.create(name=name, key_hash=hash_key(key))
        else:
            client = ApiClient.objects.filter(name=name).first()
            if client is None:
                raise CommandError(f"{name} não existe.")
            if action == "revoke":
                client.active = False
                client.save(update_fields=["active"])
                self.stdout.write(self.style.SUCCESS(f"{name}: chave revogada."))
                return
            key = new_key()
            client.key_hash, client.active = hash_key(key), True
            client.save(update_fields=["key_hash", "active"])
        self.stdout.write(self.style.SUCCESS(f"{name}: guarde a chave, ela não será mostrada de novo:"))
        self.stdout.write(key)
