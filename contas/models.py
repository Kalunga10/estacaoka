import hashlib
import secrets
from django.db import models
from django.utils import timezone


class ChaveAPI(models.Model):
    ESCOPO_LEITURA = "leitura"
    ESCOPO_ESCRITA = "escrita"
    ESCOPO_ADMIN = "admin"

    ESCOPOS = [
        (ESCOPO_LEITURA, "Leitura"),
        (ESCOPO_ESCRITA, "Leitura e escrita"),
        (ESCOPO_ADMIN, "Administração"),
    ]

    nome = models.CharField(max_length=100)
    prefixo = models.CharField(max_length=16, db_index=True, editable=False)
    chave_hash = models.CharField(max_length=64, unique=True, editable=False)
    escopo = models.CharField(max_length=16, choices=ESCOPOS, default=ESCOPO_ESCRITA)
    ativa = models.BooleanField(default=True, db_index=True)
    expira_em = models.DateTimeField(null=True, blank=True)
    revogada_em = models.DateTimeField(null=True, blank=True)
    ultimo_uso_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Chave de API"
        verbose_name_plural = "Chaves de API"
        ordering = ["-criado_em"]

    def __str__(self):
        return f"{self.nome} ({self.prefixo}...)"

    @staticmethod
    def hash_chave(chave_bruta: str) -> str:
        return hashlib.sha256(chave_bruta.encode("utf-8")).hexdigest()

    @classmethod
    def gerar_chave(cls, nome: str, escopo: str = ESCOPO_ESCRITA, expira_em=None):
        chave_bruta = f"metgo_{secrets.token_urlsafe(32)}"
        prefixo = chave_bruta[:14]
        obj = cls.objects.create(
            nome=nome,
            prefixo=prefixo,
            chave_hash=cls.hash_chave(chave_bruta),
            escopo=escopo,
            expira_em=expira_em,
        )
        return obj, chave_bruta

    def revogar(self):
        agora = timezone.now()
        self.ativa = False
        self.revogada_em = agora
        self.save(update_fields=["ativa", "revogada_em"])

    def esta_valida(self) -> bool:
        if not self.ativa or self.revogada_em is not None:
            return False
        if self.expira_em and timezone.now() >= self.expira_em:
            return False
        return True