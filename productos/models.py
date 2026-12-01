from django.db import models
from django.db.models.functions import Lower


class Productos(models.Model):
    id_producto = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=100)
    stock_actual = models.IntegerField()
    stock_minimo = models.IntegerField(blank=True, null=True)
    descripcion = models.CharField(max_length=255, blank=True, null=True)
    estado = models.BooleanField()
    foto = models.FileField(upload_to='productos/',max_length=250, blank=True, null=True)
    precio_venta = models.DecimalField(
        max_digits=12, decimal_places=2, blank=True, null=True,
    )
    id_marca = models.ForeignKey('Marcas', models.DO_NOTHING, db_column='id_marca')
    id_categoria = models.ForeignKey('Categorias', models.DO_NOTHING, db_column='id_categoria')
    id_descuento = models.ForeignKey('Descuentos', models.DO_NOTHING, db_column='id_descuento')

    class Meta:
        db_table = 'productos'

    def __str__(self):
        return f"{self.nombre} | Marca: {self.id_marca} | Stock: {self.stock_actual}"


class Marcas(models.Model):
    id_marca = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=80)
    estado = models.BooleanField(default=True)

    class Meta:
        db_table = 'marcas'
        constraints = [
            models.UniqueConstraint(
                Lower('nombre'), name='marcas_nombre_unico'
            ),
        ]

    def __str__(self):
        return f"Marca: {self.nombre}"


class Categorias(models.Model):
    id_categoria = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=80)
    descripcion = models.CharField(max_length=80, blank=True, null=True)
    estado = models.BooleanField()

    class Meta:
        db_table = 'categorias'
        constraints = [
            models.UniqueConstraint(
                Lower('nombre'), name='categorias_nombre_unico'
            ),
        ]

    def __str__(self):
        return f"Categoría: {self.nombre}"


class Descuentos(models.Model):
    id_descuento = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=80)
    mayorista = models.BooleanField()
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    estado = models.BooleanField(default=True)

    class Meta:
        db_table = 'descuentos'
        constraints = [
            models.UniqueConstraint(
                Lower('nombre'), name='descuentos_nombre_unico'
            ),
        ]

    def __str__(self):
        return f"Descuento: {self.nombre}"
