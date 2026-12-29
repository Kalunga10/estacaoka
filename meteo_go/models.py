from django.db import models


class Estacao(models.Model):
    regiao = models.CharField(max_length=16, blank=True, default="")
    uf = models.CharField(max_length=2, db_index=True, blank=True, default="")
    estacao = models.CharField(max_length=120)
    codigo_wmo = models.CharField(max_length=16, unique=True, db_index=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    altitude = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    data_fundacao = models.DateField(null=True, blank=True)
    ativa = models.BooleanField(default=True, db_index=True)

    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["uf", "codigo_wmo"]
        verbose_name = "Estação Meteorológica"
        verbose_name_plural = "Estações Meteorológicas"

    def __str__(self):
        return f"{self.codigo_wmo} - {self.estacao} ({self.uf or '-'})"


class RegistroMeteorologico(models.Model):
    estacao_ref = models.ForeignKey(
        Estacao,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="registros",
        to_field="codigo_wmo",
        db_column="estacao_codigo_wmo",
    )
    codigo = models.CharField(max_length=16, db_index=True)
    estacao = models.CharField(max_length=120, default="-")
    data_hora_brt = models.DateTimeField(db_index=True)
    data_brt = models.CharField(max_length=10, db_index=True)
    hora_brt = models.CharField(max_length=5, db_index=True)

    data_utc = models.CharField(max_length=10, default="-")
    hora_utc = models.CharField(max_length=8, default="-")

    temp_inst_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    temp_max_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    temp_min_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    umid_inst_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    umid_max_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    umid_min_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    pto_orvalho_inst_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    pto_orvalho_max_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    pto_orvalho_min_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    pressao_inst_hpa = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    pressao_max_hpa = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    pressao_min_hpa = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    vento_vel_ms = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    vento_dir_graus = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    vento_raj_ms = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    radiacao_kj_m2 = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    chuva_mm = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)

    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("codigo", "data_hora_brt")
        ordering = ["-data_hora_brt", "codigo"]
        verbose_name = "Registro Meteorológico"
        verbose_name_plural = "Registros Meteorológicos"

    def __str__(self):
        return f"{self.codigo} - {self.estacao} ({self.data_brt} {self.hora_brt})"