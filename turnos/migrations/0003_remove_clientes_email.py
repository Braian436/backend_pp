from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('turnos', '0002_clientes_email'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='clientes',
            name='email',
        ),
    ]
